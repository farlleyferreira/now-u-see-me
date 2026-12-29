"""Tests for CARD-FLOW-OPS: dispatcher TTL/retry/cooldown/parent promotion (#77),
audited stuck-card unlock/retry/verify (#79) and doctor merged-MR stuck detection (#82)."""
import io
import json
import sys
import unittest
from pathlib import Path

from nowuseeme import cli, dispatcher, doctor, mcp_server, paths
from nowuseeme.app import open_service
from nowuseeme.service import Refused
from nowuseeme.store import SCHEMA_VERSION, Store
from tests.support import TempHome


def _setup(svc, root="/x"):
    """Return (demand_id, card_id) for a lean demand in execution."""
    pid = svc.register_project("demo", root)
    did = svc.open_demand(pid, "Test demand", "operator")
    svc.set_track(did, "lean", "product-agent", "test", set())
    svc.save_document(did, "summary", "# S", "product-agent")
    svc.advance_phase(did, "product-agent")
    svc.save_document(did, "summary", "# S", "product-agent")
    mid = svc.record_operator_message("approved", "s1", did)
    svc.decide(did, "summary", "approved", "operator", mid)
    svc.advance_phase(did, "product-agent")
    cid = svc.create_card(did, "task", "My task",
                          complexity="low", impact="low", risk="low",
                          justification="changes index.html")
    return did, cid


class DispatcherTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_expired_claim_ttl_is_reclaimed(self):
        item = dispatcher.enqueue(self.store, "dem", "card1", now=0, claim_ttl=10)
        first = dispatcher.claim(self.store, "agent-a", item_id=item, now=0)
        self.assertEqual(first["status"], "claimed")
        self.assertEqual(first["claim_expires_at"], 10.0)
        # TTL expired: another agent can claim the same item.
        second = dispatcher.claim(self.store, "agent-b", item_id=item, now=11)
        self.assertIsNotNone(second)
        self.assertEqual(second["claimed_by"], "agent-b")
        # The stale owner can no longer complete or fail the item.
        self.assertFalse(dispatcher.complete(self.store, item, agent="agent-a", now=12))
        self.assertTrue(dispatcher.complete(self.store, item, agent="agent-b", now=12))
        self.assertEqual(dispatcher.get(self.store, item)["status"], "done")

    def test_complete_after_expiry_requeues(self):
        item = dispatcher.enqueue(self.store, "dem", "card1", now=0, claim_ttl=10)
        dispatcher.claim(self.store, "agent-a", item_id=item, now=0)
        self.assertFalse(dispatcher.complete(self.store, item, agent="agent-a", now=11))
        self.assertEqual(dispatcher.get(self.store, item)["status"], "queued")

    def test_fail_limit_two_becomes_gave_up(self):
        item = dispatcher.enqueue(self.store, "dem", "card1", now=0)
        dispatcher.claim(self.store, "agent-a", item_id=item, now=0)
        self.assertEqual(dispatcher.fail(self.store, item, "boom", agent="agent-a", now=0), "queued")
        self.assertEqual(dispatcher.get(self.store, item)["attempts"], 1)
        self.assertIsNotNone(dispatcher.claim(self.store, "agent-a", item_id=item, now=1))
        self.assertEqual(dispatcher.fail(self.store, item, "boom", agent="agent-a", now=1), "gave_up")
        self.assertEqual(dispatcher.get(self.store, item)["attempts"], 2)
        self.assertIsNone(dispatcher.claim(self.store, "agent-a", item_id=item, now=2))
        # Explicit requeue resets the counter.
        self.assertTrue(dispatcher.requeue(self.store, item, now=2))
        self.assertEqual(dispatcher.get(self.store, item)["status"], "queued")
        self.assertEqual(dispatcher.get(self.store, item)["attempts"], 0)
        self.assertIsNotNone(dispatcher.claim(self.store, "agent-a", item_id=item, now=2))

    def test_rate_limit_cooldown_delays_retry(self):
        item = dispatcher.enqueue(self.store, "dem", "card1", now=0, cooldown=60)
        dispatcher.claim(self.store, "agent-a", item_id=item, now=0)
        status = dispatcher.fail(self.store, item, "429", agent="agent-a", rate_limited=True, now=0)
        self.assertEqual(status, "queued")
        row = dispatcher.get(self.store, item)
        self.assertEqual(row["available_at"], 60.0)
        self.assertIsNone(dispatcher.claim(self.store, "agent-a", item_id=item, now=59))
        self.assertIsNotNone(dispatcher.claim(self.store, "agent-a", item_id=item, now=60))

    def test_parent_promoted_after_children_done(self):
        parent = dispatcher.enqueue(self.store, "dem", "parent-card", now=0)
        c1 = dispatcher.enqueue(self.store, "dem", "child-1", parent_id=parent, now=0)
        c2 = dispatcher.enqueue(self.store, "dem", "child-2", parent_id=parent, now=0)
        self.assertEqual(dispatcher.get(self.store, parent)["status"], "waiting")
        self.assertEqual(dispatcher.get(self.store, c1)["status"], "queued")
        self.assertEqual(dispatcher.get(self.store, c1)["parent_id"], parent)

        dispatcher.claim(self.store, "a", item_id=c1, now=0)
        self.assertTrue(dispatcher.complete(self.store, c1, agent="a", now=1))
        self.assertEqual(dispatcher.get(self.store, parent)["status"], "waiting")

        dispatcher.claim(self.store, "a", item_id=c2, now=1)
        self.assertTrue(dispatcher.complete(self.store, c2, agent="a", now=2))
        self.assertEqual(dispatcher.get(self.store, parent)["status"], "queued")
        claimed = dispatcher.claim(self.store, "a", item_id=parent, now=2)
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed["id"], parent)


class CardAuditTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()
        self.did, self.cid = _setup(self.svc)

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def _audits(self, action=None):
        if action is None:
            return self.svc.store.conn.execute(
                "SELECT * FROM card_audits WHERE card_id=? ORDER BY created_at", (self.cid,)).fetchall()
        return self.svc.store.conn.execute(
            "SELECT * FROM card_audits WHERE card_id=? AND action=? ORDER BY created_at",
            (self.cid, action)).fetchall()

    def test_unlock_clears_blocked_and_audits(self):
        self.svc.block_card(self.cid, "operator", "waiting")
        aid = self.svc.unlock_card(self.cid, "operator", "go ahead")
        card = self.svc.store.conn.execute("SELECT blocked FROM cards WHERE id=?", (self.cid,)).fetchone()
        self.assertEqual(card["blocked"], 0)
        rows = self._audits("unlock")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], aid)
        self.assertEqual(rows[0]["actor"], "operator")
        self.assertEqual(rows[0]["reason"], "go ahead")
        tr = self.svc.store.conn.execute(
            "SELECT * FROM transitions WHERE card_id=? AND from_state='blocked' ORDER BY id DESC",
            (self.cid,)).fetchone()
        self.assertIsNotNone(tr)
        self.assertEqual(tr["to_state"], "planned")

    def test_unlock_refuses_not_blocked_and_wrong_role(self):
        with self.assertRaises(Refused) as cm:
            self.svc.unlock_card(self.cid, "operator")
        self.assertEqual(cm.exception.code, "not_blocked")
        self.svc.block_card(self.cid, "operator")
        with self.assertRaises(Refused) as cm:
            self.svc.unlock_card(self.cid, "developer-agent")
        self.assertEqual(cm.exception.code, "wrong_role")

    def test_unlock_touch_limit(self):
        for _ in range(3):
            self.svc.block_card(self.cid, "operator")
            self.svc.unlock_card(self.cid, "operator")
        self.svc.block_card(self.cid, "operator")
        with self.assertRaises(Refused) as cm:
            self.svc.unlock_card(self.cid, "operator")
        self.assertEqual(cm.exception.code, "touch_limit_reached")
        self.assertEqual(len(self._audits("unlock")), 3)

    def test_retry_returns_security_card_to_dev_and_audits(self):
        self.svc.add_criterion(self.did, "prd", "works", card_id=self.cid, actor="planner-agent")
        self.svc.move_card(self.cid, "dev", "developer-agent")
        self.svc.add_evidence(self.did, "commit", "diff", card_id=self.cid,
                              commit_sha="a" * 40, author="developer-agent")
        self.svc.move_card(self.cid, "security", "developer-agent")
        item = dispatcher.enqueue(self.svc.store, self.did, self.cid, now=0)
        dispatcher.claim(self.svc.store, "runner", item_id=item, now=0)
        dispatcher.fail(self.svc.store, item, "x", agent="runner", now=0)
        dispatcher.claim(self.svc.store, "runner", item_id=item, now=0)
        dispatcher.fail(self.svc.store, item, "x", agent="runner", now=0)
        self.assertEqual(dispatcher.get(self.svc.store, item)["status"], "gave_up")

        out = self.svc.retry_card(self.cid, "operator", "restart")
        self.assertEqual(out["from_column"], "security")
        self.assertEqual(out["to_column"], "dev")
        card = self.svc.store.conn.execute("SELECT column_name, blocked FROM cards WHERE id=?",
                                           (self.cid,)).fetchone()
        self.assertEqual(card["column_name"], "dev")
        self.assertEqual(card["blocked"], 0)
        rows = self._audits("retry")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], out["audit_id"])
        item_row = dispatcher.get(self.svc.store, item)
        self.assertEqual(item_row["status"], "queued")
        self.assertEqual(item_row["attempts"], 0)

    def test_verify_card_audits_and_reports_problems(self):
        self.svc.block_card(self.cid, "operator")
        out = self.svc.verify_card(self.cid, "operator")
        self.assertFalse(out["healthy"])
        self.assertIn("card is blocked", out["problems"])
        self.assertTrue(out["audit_id"].startswith("aud_"))
        self.assertEqual(len(self._audits("verify")), 1)
        self.svc.unlock_card(self.cid, "operator")
        out2 = self.svc.verify_card(self.cid, "manager-agent")
        self.assertTrue(out2["healthy"])
        self.assertEqual(out2["problems"], [])
        self.assertEqual(len(self._audits("verify")), 2)

    def test_verify_card_wrong_role(self):
        with self.assertRaises(Refused) as cm:
            self.svc.verify_card(self.cid, "qa-agent")
        self.assertEqual(cm.exception.code, "wrong_role")


class FlowOpsCliMcpTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()
        self.did, self.cid = _setup(self.svc)

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def _run_cli(self, *argv):
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            rc = cli.main(list(argv))
        finally:
            sys.stdout = old
        return rc, buf.getvalue()

    def test_cli_card_unlock_and_verify_json(self):
        rc, _ = self._run_cli("card", "block", self.cid)
        self.assertEqual(rc, 0)
        rc, out = self._run_cli("card", "unlock", self.cid, "--json")
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["schema_version"], 1)
        self.assertFalse(data["blocked"])
        self.assertTrue(data["audit_id"].startswith("aud_"))
        rc, out = self._run_cli("card", "verify", self.cid, "--json")
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertTrue(data["healthy"])
        self.assertEqual(data["action"] if "action" in data else "verify", "verify")

    def test_cli_card_unlock_refused_exit_3(self):
        rc, _ = self._run_cli("card", "unlock", self.cid)
        self.assertEqual(rc, 3)

    def test_mcp_tools_registered_and_callable(self):
        for name in ("nusm_unlock_card", "nusm_retry_card", "nusm_verify_card"):
            self.assertIn(name, mcp_server.TOOLS)
        self.svc.block_card(self.cid, "operator")
        out = mcp_server.call(self.svc, "nusm_unlock_card",
                              {"card_id": self.cid, "actor": "operator", "reason": "mcp"})
        self.assertFalse(out["blocked"])
        verified = mcp_server.call(self.svc, "nusm_verify_card",
                                   {"card_id": self.cid, "actor": "operator"})
        self.assertTrue(verified["healthy"])
        retried = mcp_server.call(self.svc, "nusm_retry_card",
                                  {"card_id": self.cid, "actor": "manager-agent"})
        self.assertEqual(retried["to_column"], "planned")


class _Proc:
    def __init__(self, returncode=1, stdout=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = ""


class StuckMergedDoctorTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()
        self.root = str(self.home / "repo")
        self.did, self.cid = _setup(self.svc, root=self.root)
        self.svc.store.close()

    def tearDown(self):
        super().tearDown()

    def test_detects_merged_mr_via_gh(self):
        calls = []

        def runner(cmd, **kw):
            calls.append(cmd)
            if cmd[0] == "gh":
                return _Proc(0, '{"state": "MERGED", "mergedAt": "2026-12-28T00:00:00Z"}')
            return _Proc(1)

        checks = {c.name: c for c in doctor.run(runner=runner, which=lambda n: "gh" if n == "gh" else None)}
        c = checks["stuck_merged"]
        self.assertFalse(c.ok)
        self.assertIn(self.did, c.detail)
        self.assertIn("not done", c.detail)
        self.assertTrue(any(cmd[0] == "gh" for cmd in calls))

    def test_detects_merged_branch_via_git_fallback(self):
        calls = []

        def runner(cmd, **kw):
            calls.append(cmd)
            if cmd[0] == "git" and "merge-base" in cmd:
                return _Proc(0)
            return _Proc(1)

        checks = {c.name: c for c in doctor.run(runner=runner, which=lambda n: None)}
        c = checks["stuck_merged"]
        self.assertFalse(c.ok)
        self.assertIn(self.did, c.detail)
        self.assertTrue(any(cmd[0] == "git" and "merge-base" in cmd for cmd in calls))

    def test_not_merged_is_ok(self):
        checks = {c.name: c for c in doctor.run(runner=lambda cmd, **kw: _Proc(1),
                                                which=lambda n: None)}
        c = checks["stuck_merged"]
        self.assertTrue(c.ok)
        self.assertIn("no open demand", c.detail)

    def test_gh_open_state_is_not_merged(self):
        def runner(cmd, **kw):
            if cmd[0] == "gh":
                return _Proc(0, '{"state": "OPEN", "mergedAt": null}')
            return _Proc(0)

        checks = {c.name: c for c in doctor.run(runner=runner, which=lambda n: "gh" if n == "gh" else None)}
        self.assertTrue(checks["stuck_merged"].ok)

    def test_unsafe_branch_never_reaches_gh_or_git(self):
        """FINDING-L42: a branch that looks like an option is refused before any subprocess."""
        for bad in ("-oProxyCommand=x", "--upload-pack=x", "a..b", "x y"):
            with self.subTest(branch=bad):
                calls = []
                self.assertFalse(doctor._branch_merged(self.root, bad, lambda cmd, **kw: calls.append(cmd),
                                                       lambda n: "gh"))
                self.assertEqual(calls, [])

    def test_gh_runs_in_project_root_and_git_uses_full_refs(self):
        seen = []

        def runner(cmd, **kw):
            seen.append((cmd, kw.get("cwd")))
            return _Proc(1)

        doctor._branch_merged(self.root, "nusm/dem_x", runner, lambda n: "gh")
        gh = [c for c in seen if c[0][0] == "gh"][0]
        self.assertEqual(gh[1], self.root)
        git = [c for c in seen if c[0][0] == "git"][0][0]
        self.assertIn("refs/heads/nusm/dem_x", git)


class DispatcherErrorMaskingTest(TempHome):
    def test_last_error_is_masked_and_owner_is_required(self):
        """FINDING-L40/L41: errors are masked before storage; complete/fail always check the owner."""
        store = Store(paths.db_path())
        try:
            item = dispatcher.enqueue(store, None, now=0)
            dispatcher.claim(store, "agent-a", item_id=item, now=0)
            token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
            self.assertEqual(dispatcher.fail(store, item, f"boom {token}", agent="agent-b", now=1), "claimed")
            dispatcher.fail(store, item, f"boom {token}", agent="agent-a", now=1)
            self.assertNotIn(token, (dispatcher.get(store, item) or {}).get("last_error") or "")
            with self.assertRaises(TypeError):
                dispatcher.complete(store, item, now=2)  # type: ignore[call-arg]
        finally:
            store.close()


class FlowOpsMigrationTest(TempHome):
    def test_v12_upgrade_creates_flow_ops_tables_with_backup(self):
        db = self.home / "migrate.db"
        backups = self.home / "backups"
        s = Store(db)
        s.conn.execute("DROP TABLE dispatcher_items")
        s.conn.execute("DROP TABLE card_audits")
        s.conn.execute("UPDATE meta SET value='12' WHERE key='schema_version'")
        s.migrate(backups)
        self.assertEqual(s.schema_version(), SCHEMA_VERSION)
        self.assertEqual(SCHEMA_VERSION, 13)
        tables = {r[0] for r in s.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"dispatcher_items", "card_audits"} <= tables)
        files = list(Path(backups).glob("nowuseeme-v12-pre-migrate-*.db"))
        self.assertTrue(files, "pre-migration backup must be written")
        self.assertTrue(Path(str(files[0]) + ".sha256").exists())
        s.close()
