import subprocess
import unittest
from pathlib import Path

from nowuseeme import claims, flow, paths
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class ClaimsTest(TempHome):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.repo / "app.py").write_text("a\nb\nc\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t", "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                       check=True)
        self.sha = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                                  check=True).stdout.strip()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("demo", str(self.repo))
        self.did = self.svc.open_demand(pid, "t", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def verdict(self, cid):
        return self.store.conn.execute("SELECT verdict FROM claims WHERE id=?", (cid,)).fetchone()[0]

    def test_verdicts(self):
        c = {
            "fl_ok": self.svc.add_claim(self.did, "scout-agent", "x", "file_line", "app.py:3"),
            "fl_bad": self.svc.add_claim(self.did, "scout-agent", "x", "file_line", "app.py:99"),
            "fl_missing": self.svc.add_claim(self.did, "scout-agent", "x", "file_line", "nope.py:1"),
            "commit_ok": self.svc.add_claim(self.did, "developer-agent", "x", "commit", self.sha),
            "commit_bad": self.svc.add_claim(self.did, "developer-agent", "x", "commit", "deadbeef" * 5),
            "crit_bad": self.svc.add_claim(self.did, "qa-agent", "x", "criterion", "crt_missing"),
            "other": self.svc.add_claim(self.did, "product-agent", "x", "other", "market says"),
            "empty": self.svc.add_claim(self.did, "product-agent", "x", "file_line", ""),
            "test_none": self.svc.add_claim(self.did, "qa-agent", "x", "test", "test_login"),
        }
        crit = self.svc.add_criterion(self.did, "prd", "401 on bad password", actor="planner-agent")
        c["crit_ok"] = self.svc.add_claim(self.did, "qa-agent", "x", "criterion", crit)
        self.svc.add_evidence(self.did, "test_result", "test_login: passed", author="qa-agent")
        c["test_ok"] = self.svc.add_claim(self.did, "qa-agent", "x", "test", "test_login")
        self.svc.add_evidence(self.did, "test_result", "test_logout: failed", author="qa-agent")
        c["test_bad"] = self.svc.add_claim(self.did, "qa-agent", "x", "test", "test_logout")
        counts = claims.verify(self.store, self.did, self.repo)
        expect = {"fl_ok": "verified", "fl_bad": "contradicted", "fl_missing": "contradicted",
                  "commit_ok": "verified", "commit_bad": "contradicted", "crit_bad": "contradicted",
                  "crit_ok": "verified", "other": "unverifiable", "empty": "no_evidence",
                  "test_ok": "verified", "test_bad": "contradicted"}
        for k, v in expect.items():
            self.assertEqual(self.verdict(c[k]), v, k)
        self.assertEqual(self.verdict(c["test_none"]), "verified")  # evidence for test_login now exists
        self.assertEqual(sum(counts.values()), len(c))

    def test_all_digit_short_sha_is_still_a_commit(self):
        self.assertTrue(claims._looks_like_sha("1234567"))
        self.assertTrue(claims._looks_like_sha("0" * 40))
        self.assertFalse(claims._looks_like_sha("123456"))  # too short to be a SHA

    def test_multi_reference_refs(self):
        (self.repo / "src").mkdir()
        (self.repo / "src" / "svc.py").write_text("\n".join(f"l{i}" for i in range(1, 11)) + "\n", encoding="utf-8")
        git = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-qm", "y"], check=True)
        sha2 = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
        (self.repo / "src" / "svc.py").write_text("short\n", encoding="utf-8")  # drift after the pinned commit
        crit = self.svc.add_criterion(self.did, "prd", "c", actor="planner-agent")
        ev = self.svc.add_evidence(self.did, "log", "x", author="scout-agent")
        add = lambda kind, ref: self.svc.add_claim(self.did, "qa-agent", "x", kind, ref)  # noqa: E731
        c = {
            "range_list": add("file_line", "app.py:1-3; app.py:2,3"),
            "range_out": add("file_line", "app.py:2-9"),
            "short_path_pinned": add("file_line", f"svc.py:4-10@{sha2[:12]}"),
            "sha_prefixed": add("file_line", f"{sha2}:src/svc.py:10"),
            "drifted_unpinned": add("file_line", "src/svc.py:10"),
            "mixed_ok": add("other", f"app.py:2, commit {self.sha[:7]}, {crit}, {ev}"),
            "mixed_bad_id": add("other", f"app.py:2; evd_{'0' * 12}"),
            "commit_list": add("commit", f"{self.sha}; {sha2[:10]}"),
            "commit_list_bad": add("commit", f"{self.sha}; 0bad1234cafe"),
            "outside_root": add("file_line", "../../etc/passwd.txt:1"),
            "words_only": add("other", "looked at the board"),
            "test_with_file": add("test", "app.py:3"),
            "path_at_sha": add("commit", f"svc.py@{sha2}"),
            "path_at_sha_missing": add("commit", f"nope.py@{sha2}"),
            "path_at_bad_sha": add("commit", "svc.py@0bad1234cafe"),
            "command_at_sha": add("test", f"pytest -q @ {sha2[:7]}"),
        }
        claims.verify(self.store, self.did, self.repo)
        expect = {"range_list": "verified", "range_out": "contradicted", "short_path_pinned": "verified",
                  "sha_prefixed": "verified", "drifted_unpinned": "contradicted", "mixed_ok": "verified",
                  "mixed_bad_id": "contradicted", "commit_list": "verified", "commit_list_bad": "contradicted",
                  "outside_root": "contradicted", "words_only": "unverifiable", "test_with_file": "verified",
                  "path_at_sha": "verified", "path_at_sha_missing": "contradicted", "path_at_bad_sha": "contradicted",
                  "command_at_sha": "verified"}
        for k, v in expect.items():
            self.assertEqual(self.verdict(c[k]), v, k)


if __name__ == "__main__":
    unittest.main()
