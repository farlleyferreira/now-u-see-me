"""Regression tests for the independent review findings (2026-12-26)."""
import json
import multiprocessing
import os
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path

from nowuseeme import backup, docs_export, flow, hook, journal, paths
from nowuseeme.redact import mask
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store
from tests.support import SRC, TempHome


def br(name):
    return lambda cwd: name


class Base(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(self.pid, "t", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def lean_at_summary(self):
        self.svc.set_track(self.did, "lean", "product-agent", "small", set())
        self.svc.save_document(self.did, "summary", "# v1", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "# v1", "product-agent")

    def approve_summary(self, text="I approve"):
        mid = self.svc.record_operator_message(text, "s", self.did)
        return self.svc.decide(self.did, "summary", "approved", "operator", mid)


# ---- critical 1: restore -------------------------------------------------------------------
class RestoreTest(Base):
    def test_restore_oldest_twice_keeps_live_db(self):
        for _ in range(3):
            backup.create(paths.db_path(), paths.backups_dir())
        oldest = backup.list_backups(paths.backups_dir())[0]["path"]
        backup.restore(oldest, paths.db_path(), paths.backups_dir())
        self.assertTrue(oldest.exists(), "restore source must never be rotated away")
        backup.restore(oldest, paths.db_path(), paths.backups_dir())
        con = sqlite3.connect(str(paths.db_path()))
        self.assertGreater(con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0], 5)
        con.close()

    def test_restore_missing_file_refused(self):
        with self.assertRaises(RuntimeError):
            backup.restore(paths.backups_dir() / "nope.db", paths.db_path(), paths.backups_dir())

    def test_rotation_keeps_newest_by_creation_order(self):
        made = [backup.create(paths.db_path(), paths.backups_dir()) for _ in range(6)]
        kept = [b["path"] for b in backup.list_backups(paths.backups_dir())]
        self.assertEqual(kept, made[-3:])


# ---- critical 2 / high 9: gates ------------------------------------------------------------
class GateTest(Base):
    def test_new_document_version_reopens_gate(self):
        self.lean_at_summary()
        self.approve_summary()
        self.svc.save_document(self.did, "summary", "# v2 different scope", "product-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, "product-agent")
        self.assertEqual(cm.exception.code, "gate_pending")

    def test_unrelated_operator_message_is_not_an_approval(self):
        self.lean_at_summary()
        mid = self.svc.record_operator_message("what's for lunch?", "s", self.did)
        with self.assertRaises(Refused) as cm:
            self.svc.decide(self.did, "summary", "approved", "operator", mid)
        self.assertEqual(cm.exception.code, "not_an_approval")
        self.svc.decide(self.did, "summary", "rejected", "operator", mid)  # refusing is always allowed

    def test_one_message_backs_one_decision(self):
        self.lean_at_summary()
        mid = self.svc.record_operator_message("aprovado", "s", None)
        self.svc.decide(self.did, "summary", "approved", "operator", mid)
        other = self.svc.open_demand(self.pid, "other", "operator")
        self.svc.set_track(other, "lean", "product-agent", "x", set())
        self.svc.save_document(other, "summary", "# o", "product-agent")
        self.svc.advance_phase(other, "product-agent")
        self.svc.save_document(other, "summary", "# o", "product-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.decide(other, "summary", "approved", "operator", mid)
        self.assertIn(cm.exception.code, ("message_used", "not_operator"))

    def test_portuguese_approval_accepted(self):
        self.lean_at_summary()
        self.approve_summary("pode seguir, está aprovado")
        self.assertEqual(self.svc.advance_phase(self.did, "product-agent"), "execution")


# ---- high 10 / 11: roles, stale evidence, track floor ----------------------------------------
class RolesTest(Base):
    def setUp(self):
        super().setUp()
        self.lean_at_summary()
        self.approve_summary()
        self.svc.advance_phase(self.did, "product-agent")
        self.task = self.svc.create_card(self.did, "task", "x", complexity="low", impact="low", risk="low",
                                         justification="changes test files")
        self.crit = self.svc.add_criterion(self.did, "prd", "c", card_id=self.task, actor="planner-agent")

    def to_qa(self):
        self.svc.move_card(self.task, "dev", "developer-agent")
        self.svc.add_evidence(self.did, "commit", "d", card_id=self.task, commit_sha="a", author="developer-agent")
        self.svc.move_card(self.task, "security", "developer-agent")
        self.svc.add_evidence(self.did, "security_scan", "ok", card_id=self.task, author="security-agent")
        self.svc.move_card(self.task, "qa", "security-agent")

    def test_developer_cannot_write_security_or_product_evidence(self):
        for kind in ("security_scan", "product_validation", "test_result"):
            with self.assertRaises(Refused):
                self.svc.add_evidence(self.did, kind, "x", card_id=self.task, author="developer-agent")

    def test_wrong_role_cannot_move(self):
        self.svc.move_card(self.task, "dev", "developer-agent")
        self.svc.add_evidence(self.did, "commit", "d", card_id=self.task, commit_sha="a", author="developer-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.task, "security", "qa-agent")
        self.assertEqual(cm.exception.code, "wrong_role")

    def test_stale_evidence_does_not_pass_after_bounce(self):
        self.to_qa()
        self.svc.move_card(self.task, "dev", "qa-agent", "bug")
        with self.assertRaises(Refused):
            self.svc.move_card(self.task, "security", "developer-agent")  # old commit does not count

    def test_bounce_reopens_criteria(self):
        self.to_qa()
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=self.task, author="qa-agent")
        self.svc.set_criterion(self.crit, "verified", ev, "qa-agent")
        self.svc.move_card(self.task, "dev", "qa-agent", "regression")
        st = self.store.conn.execute("SELECT status FROM criteria WHERE id=?", (self.crit,)).fetchone()[0]
        self.assertEqual(st, "open")

    def test_nonexistent_evidence_refused(self):
        with self.assertRaises(Refused):
            self.svc.set_criterion(self.crit, "verified", "evd_fake", "qa-agent")

    def test_task_needs_subtasks_done(self):
        self.svc.create_card(self.did, "subtask", "sub", parent_id=self.task)
        self.to_qa()
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=self.task, author="qa-agent")
        self.svc.set_criterion(self.crit, "verified", ev, "qa-agent")
        self.svc.move_card(self.task, "validation", "qa-agent")
        self.svc.add_evidence(self.did, "product_validation", "ok", card_id=self.task, author="product-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.task, "done", "product-agent")
        self.assertEqual(cm.exception.code, "subtasks_open")

    def test_invalid_enum_is_refused_not_quarantined(self):
        with self.assertRaises(Refused) as cm:
            self.svc.create_card(self.did, "bogus", "x")
        self.assertEqual(cm.exception.code, "invalid")
        self.assertFalse(list(paths.quarantine_dir().glob("*.json")) if paths.quarantine_dir().exists() else [])


class TrackFloorTest(Base):
    def test_floor_is_sticky(self):
        self.svc.set_track(self.did, "standard", "product-agent", "auth", {"data"})
        with self.assertRaises(Refused) as cm:
            self.svc.set_track(self.did, "lean", "product-agent", "changed my mind", set())
        self.assertEqual(cm.exception.code, "track_floor")


# ---- high 7 / 8: masking -------------------------------------------------------------------
class MaskingTest(Base):
    def test_no_false_positives(self):
        for text in ("risk-assessment-for-payment-module", "src/task-scheduler-service-impl.py:10",
                     "max_tokens=4096", "token_count: 12", "C:/work/risk-management-platform-backend"):
            self.assertEqual(mask(text), text)

    def test_paths_and_refs_never_masked(self):
        root = "C:/work/risk-management-platform-backend"
        a = self.svc.register_project("p", root)
        self.assertEqual(self.svc.register_project("p", root), a)
        cid = self.svc.add_claim(self.did, "scout-agent", "x", "file_line", "src/task-scheduler-service-impl.py:10")
        ref = self.store.conn.execute("SELECT ref FROM claims WHERE id=?", (cid,)).fetchone()[0]
        self.assertEqual(ref, "src/task-scheduler-service-impl.py:10")

    def test_checkpoint_detail_stays_valid_json(self):
        self.svc.record_checkpoint("pre_tool_call", "s", "terminal", {"args": {"command": 'echo "TOKEN=abcdef"'}})
        detail = self.store.conn.execute("SELECT detail FROM checkpoints").fetchone()[0]
        self.assertIn("***", json.loads(detail)["args"]["command"])

    def test_document_sha_matches_stored_content(self):
        self.svc.save_document(self.did, "prd", "api_key=supersecretvalue\r\nline", "product-agent")
        docs_export.export(self.store, self.did, self.home)
        self.assertEqual(docs_export.scan_edits(self.store, self.did, self.home, self.svc), [])

    def test_text_evidence_masked(self):
        eid = self.svc.add_evidence(self.did, "log", "GITHUB_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123")
        self.assertNotIn(b"ghp_abcdefghijklmnop", self.svc.read_evidence(eid))

    def test_bom_edit_detected(self):
        self.svc.save_document(self.did, "prd", "# PRD", "product-agent")
        f = docs_export.export(self.store, self.did, self.home)[0]
        f.write_bytes(b"\xef\xbb\xbf" + f.read_bytes() + b"\nedited")
        self.assertEqual(docs_export.scan_edits(self.store, self.did, self.home, self.svc),
                         ["prd.md: saved as version 2"])


# ---- critical 3 / 4 / high 12: journal -----------------------------------------------------
def _poster(home, n, q):
    os.environ["NUSM_HOME"] = home
    sys.path.insert(0, str(SRC))
    from nowuseeme import flow as f
    from nowuseeme import paths as p
    from nowuseeme.service import Service as S
    from nowuseeme.store import Store as St
    st = St(p.db_path())
    svc = S(st, f.load())
    errors = 0
    for i in range(n):
        try:
            svc.post(None, "qa-agent", f"m{i}")
        except Exception:  # noqa: BLE001
            errors += 1
    st.close()
    q.put(errors)


class JournalConcurrencyTest(Base):
    def test_concurrent_writers_no_errors_no_duplicates(self):
        ctx = multiprocessing.get_context("spawn")
        q = ctx.Queue()
        procs = [ctx.Process(target=_poster, args=(str(self.home), 25, q)) for _ in range(4)]
        for pr in procs:
            pr.start()
        for pr in procs:
            pr.join(120)
        errors = sum(q.get(timeout=5) for _ in procs)
        n = self.store.conn.execute("SELECT count(*) FROM messages WHERE author='qa-agent'").fetchone()[0]
        self.assertEqual((errors, n), (0, 100))

    def test_locked_db_does_not_quarantine(self):
        other = sqlite3.connect(str(paths.db_path()), timeout=0.1, isolation_level=None)
        other.execute("BEGIN IMMEDIATE")
        journal.record("message", [{"op": "insert", "table": "messages", "row": {
            "author": "qa-agent", "kind": "message", "text": "x", "created_at": 1.0}}])
        self.store.conn.execute("PRAGMA busy_timeout=100")
        r = journal.replay(self.store)
        self.assertEqual((r.pending, len(r.quarantined)), (1, 0))
        other.execute("ROLLBACK")
        other.close()
        self.assertEqual(journal.replay(self.store).applied, 1)

    def test_kind_cannot_touch_other_tables(self):
        journal.record("message", [{"op": "insert", "table": "decisions", "row": {
            "id": "dec_x", "demand_id": self.did, "gate": "summary", "verdict": "approved", "actor": "operator",
            "by_proxy": 0, "created_at": 1.0}}])
        r = journal.replay(self.store)
        self.assertEqual(len(r.quarantined), 1)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM decisions").fetchone()[0], 0)


# ---- critical 5 / 6: hook -------------------------------------------------------------------
class HookBypassTest(unittest.TestCase):
    def blocked(self, cmd, branch="nusm/d1"):
        r = hook.decide_terminal(cmd, "/repo", br(branch))
        return r is not None and r["action"] == "block"

    def test_push_variants_blocked(self):
        for cmd in ("/usr/bin/git push", '"C:/Program Files/Git/cmd/git.exe" push', "sh -c 'git push'",
                    "echo $(git push)", "(git push)", "git -c alias.p=push p", "git send-pack origin",
                    "git subtree push --prefix x origin main", "git rebase -i HEAD~2; git push --force"):
            self.assertTrue(self.blocked(cmd), cmd)

    def test_switch_then_mutate_main_blocked(self):
        for cmd in ("git checkout main && git commit -am x", "git switch main; git merge feature"):
            self.assertTrue(self.blocked(cmd), cmd)

    def test_more_mutations_on_main(self):
        for cmd in ("git pull", "git update-ref refs/heads/main HEAD"):
            self.assertTrue(self.blocked(cmd, branch="main"), cmd)
        for cmd in ("git branch -f main HEAD", "git fetch . HEAD:main", "git update-ref refs/heads/main HEAD"):
            self.assertTrue(self.blocked(cmd), cmd)

    def test_unknown_branch_needs_approval(self):
        self.assertEqual(hook.decide_terminal("git commit -m x", "/repo", br(None))["action"], "approve")

    def test_rm_variants(self):
        for cmd in ("rm -r -f /", "rm -rf ~", "rm -rf $HOME", "rm --recursive --force /etc", "rm -rf build ../x"):
            self.assertIsNotNone(hook.decide_terminal(cmd, "/repo/wt", br("x")), cmd)

    def test_execute_code_is_checked(self):
        r = hook.decide_tool("execute_code", {"code": "import subprocess; subprocess.run(['git','push'])"}, "/r",
                             "developer-agent", br("x"))
        self.assertIsNone(r)  # list-form argv is not shell text; documented limit
        r = hook.decide_tool("execute_code", {"code": "os.system('git push origin main')"}, "/r", "developer-agent",
                             br("x"))
        self.assertEqual(r["action"], "block")


class HookIdentityTest(Base):
    def test_agent_cannot_act_as_another(self):
        r = hook.decide_tool("mcp__nusm__nusm_add_evidence", {"author": "security-agent"}, None,
                             "developer-agent")
        self.assertEqual(r["action"], "block")

    def test_agents_never_decide(self):
        r = hook.decide_tool("mcp__nusm__nusm_decide", {"actor": "operator"}, None, "product-agent")
        self.assertEqual(r["action"], "block")

    def test_host_session_is_relay_only(self):
        self.assertEqual(hook.decide_tool("mcp__nusm__nusm_move_card", {"actor": "qa-agent"}, None,
                                          "operator")["action"], "block")
        self.assertEqual(hook.decide_tool("mcp__nusm__nusm_post", {"author": "product-agent"}, None,
                                          "operator")["action"], "block")
        self.assertIsNone(hook.decide_tool("mcp__nusm__nusm_post", {"author": "host"}, None, "operator"))

    def test_data_dir_writes_blocked(self):
        r = hook.decide_tool("write_file", {"path": str(paths.journal_dir() / "x.json")}, None, "developer-agent")
        self.assertEqual(r["action"], "block")

    def test_fail_closed_on_bad_input(self):
        res = hook.handle({"hook_event_name": "pre_tool_call", "tool_name": "terminal", "tool_input": "git push",
                           "profile": "nusm-developer"},
                          self.svc, git_branch=br("x"))
        self.assertEqual(res["action"], "block")

    def test_broken_journal_still_blocks(self):
        paths.journal_dir().parent.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.rmtree(paths.journal_dir(), ignore_errors=True)
        paths.journal_dir().write_text("not a dir", encoding="utf-8")
        res = hook.handle({"hook_event_name": "pre_tool_call", "tool_name": "terminal", "profile": "nusm-developer",
                           "tool_input": {"command": "git push"}}, self.svc, git_branch=br("x"))
        self.assertEqual(res["action"], "block")
        paths.journal_dir().unlink()

    def test_operator_message_gets_host_demand(self):
        hook.handle({"hook_event_name": "pre_tool_call", "session_id": "host", "profile": "default",
                     "tool_name": "mcp__nusm__nusm_post", "tool_input": {"demand_id": self.did, "author": "host"}},
                    self.svc)
        hook.handle({"hook_event_name": "pre_llm_call", "session_id": "host", "profile": "default",
                     "extra": {"user_message": "yes"}}, self.svc)
        d = self.store.conn.execute("SELECT demand_id FROM messages WHERE author='operator'").fetchone()[0]
        self.assertEqual(d, self.did)


class LiveTestBugRegressions(Base):
    """Regression tests for bugs found during live test (2026-12-27, demand dem_93816e19b7fd)."""

    # BUG-C: lean track advanced from interview to summary_review without saving summary document
    def test_bug_c_lean_advance_requires_summary_document(self):
        """advance_phase interview→summary_review must fail if no summary document exists."""
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, actor="product-agent")
        self.assertEqual(cm.exception.code, "document_missing")

    def test_bug_c_lean_advance_succeeds_after_saving_summary(self):
        """advance_phase interview→summary_review succeeds once summary is saved."""
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        row = self.store.conn.execute("SELECT phase FROM demands WHERE id=?", (self.did,)).fetchone()
        self.assertEqual(row[0], "summary_review")

    def test_bug_c_standard_advance_requires_prd_document(self):
        """advance_phase interview→prd_review must fail if no prd document exists."""
        self.svc.set_track(self.did, "standard", actor="product-agent", reason="full", risk_flags=set())
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, actor="product-agent")
        self.assertEqual(cm.exception.code, "document_missing")

    def test_bug_c_standard_advance_succeeds_after_saving_prd(self):
        """advance_phase interview→prd_review succeeds once prd is saved."""
        self.svc.set_track(self.did, "standard", actor="product-agent", reason="full", risk_flags=set())
        self.svc.save_document(self.did, "prd", "# PRD\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        row = self.store.conn.execute("SELECT phase FROM demands WHERE id=?", (self.did,)).fetchone()
        self.assertEqual(row[0], "prd_review")

    # BUG-B: product-agent SOUL must mention is_evaluation=true for scout cards
    def test_bug_b_product_soul_mentions_is_evaluation(self):
        """product-agent SOUL must instruct to pass is_evaluation=true for scout evaluation cards."""
        from nowuseeme.profiles import render
        soul = render("product-agent")
        self.assertIn("is_evaluation", soul,
                      "product-agent SOUL must mention is_evaluation so the agent passes it when creating scout cards")


if __name__ == "__main__":
    unittest.main()
