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
        crit = self.svc.add_criterion(self.did, "prd", "401 on bad password")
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


if __name__ == "__main__":
    unittest.main()
