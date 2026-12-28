"""Tests for auto-session mode B (AC-09).

Coverage:
- Schema: auto_sessions table present after migration.
- reserve(): creates row, demand-lock, quota enforcement.
- release(): marks done/failed.
- dispatch(): starts background thread, calls runner, updates status.
- GATE_NEXT_AGENT mapping covers all 4 gates.
- auto_dispatch_after_decision(): triggers on approval, skips on rejection, skips
  unknown gates, suppresses errors.
- Board decide() with auto_session=True triggers dispatch (mocked runner).
- Board decide() with auto_session=False skips dispatch.
- Headless smoke: full pipeline with mocked runner reaches 'done'.
"""
import threading
import time
import unittest

from nowuseeme import board, flow, paths
from nowuseeme.auto_session import (
    GATE_NEXT_AGENT,
    AutoSessionError,
    DemandLocked,
    QuotaExceeded,
    auto_dispatch_after_decision,
    dispatch,
    release,
    reserve,
)
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


def _make_svc(home):
    store = Store(paths.db_path())
    return store, Service(store, flow.load())


def _demand_at_gate(svc, store, did, gate_phase):
    """Advance demand directly to a gate phase with the required document."""
    track = "lean" if gate_phase == "summary_review" else "standard"
    svc.set_track(did, track, "product-agent", "test", set())
    if gate_phase == "summary_review":
        svc.save_document(did, "summary", "# S\nok.", "product-agent")
        svc.advance_phase(did, "product-agent")  # interview -> summary_review
    elif gate_phase == "prd_review":
        svc.save_document(did, "prd", "# PRD\nok.", "product-agent")
        svc.advance_phase(did, "product-agent")  # interview -> prd_review
    elif gate_phase == "trd_review":
        store.conn.execute("UPDATE demands SET phase='trd_review' WHERE id=?", (did,))
        store.conn.commit()
        svc.save_document(did, "trd", "# TRD\nok.", "architect-agent")
    elif gate_phase == "plan_review":
        store.conn.execute("UPDATE demands SET phase='plan_review' WHERE id=?", (did,))
        store.conn.commit()
        svc.save_document(did, "trd", "# TRD\nok.", "architect-agent")


class SchemaTest(TempHome):
    def test_auto_sessions_table_exists(self):
        store = Store(paths.db_path())
        tables = {r[0] for r in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        store.close()
        self.assertIn("auto_sessions", tables)

    def test_schema_version_8(self):
        from nowuseeme.store import SCHEMA_VERSION
        self.assertGreaterEqual(SCHEMA_VERSION, 8)


class ReserveTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("p", str(self.home))
        self.did = self.svc.open_demand(pid, "T", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_reserve_creates_row(self):
        token = reserve(self.store, self.did, "architect-agent", triggered_by_gate="prd")
        row = self.store.conn.execute(
            "SELECT * FROM auto_sessions WHERE id=?", (token,)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "reserved")
        self.assertEqual(row["agent"], "architect-agent")
        self.assertEqual(row["triggered_by_gate"], "prd")
        self.assertEqual(row["demand_id"], self.did)

    def test_reserve_demand_lock(self):
        reserve(self.store, self.did, "architect-agent")
        with self.assertRaises(DemandLocked):
            reserve(self.store, self.did, "architect-agent")

    def test_reserve_quota_exceeded(self):
        # Use 3 different fake demand IDs; quota=1 to keep the test lean.
        for i in range(3):
            fake_did = f"dem_fake{i:012d}"
            self.store.conn.execute(
                "INSERT INTO auto_sessions(id, demand_id, agent, token, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (f"asn_fake{i:012d}", fake_did, "x", f"tok{i}", "running", 1.0))
        self.store.conn.commit()
        with self.assertRaises(QuotaExceeded):
            reserve(self.store, self.did, "architect-agent", max_concurrent=3)

    def test_reserve_quota_ok_after_done(self):
        # Slots that are 'done' don't count against quota.
        for i in range(3):
            fake_did = f"dem_done{i:012d}"
            self.store.conn.execute(
                "INSERT INTO auto_sessions(id, demand_id, agent, token, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (f"asn_done{i:012d}", fake_did, "x", f"tok{i}", "done", 1.0))
        self.store.conn.commit()
        token = reserve(self.store, self.did, "architect-agent", max_concurrent=3)
        self.assertIsNotNone(token)


class ReleaseTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("p", str(self.home))
        self.did = self.svc.open_demand(pid, "T", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_release_success(self):
        token = reserve(self.store, self.did, "architect-agent")
        release(self.store, token, success=True)
        row = self.store.conn.execute(
            "SELECT status, finished_at FROM auto_sessions WHERE id=?", (token,)).fetchone()
        self.assertEqual(row["status"], "done")
        self.assertIsNotNone(row["finished_at"])

    def test_release_failure(self):
        token = reserve(self.store, self.did, "architect-agent")
        release(self.store, token, success=False)
        row = self.store.conn.execute(
            "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
        self.assertEqual(row["status"], "failed")

    def test_release_unlocks_demand(self):
        token = reserve(self.store, self.did, "architect-agent")
        release(self.store, token, success=True)
        # Can reserve again after release.
        token2 = reserve(self.store, self.did, "planner-agent")
        self.assertIsNotNone(token2)


class DispatchTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("p", str(self.home))
        self.did = self.svc.open_demand(pid, "T", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_dispatch_calls_runner_and_marks_done(self):
        called = threading.Event()
        results = []

        def fake_runner(demand_id, agent, task):
            results.append((demand_id, agent, task))
            called.set()
            return True

        token = reserve(self.store, self.did, "architect-agent")
        ok = dispatch(self.store, token, self.did, "architect-agent",
                      "do something", runner=fake_runner)
        self.assertTrue(ok)
        called.wait(timeout=5)
        # Give the thread time to update status.
        deadline = time.time() + 5
        while time.time() < deadline:
            row = self.store.conn.execute(
                "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
            if row and row["status"] == "done":
                break
            time.sleep(0.05)
        row = self.store.conn.execute(
            "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
        self.assertEqual(row["status"], "done")
        self.assertEqual(results[0], (self.did, "architect-agent", "do something"))

    def test_dispatch_no_runner_marks_failed(self):
        import nowuseeme.auto_session as _mod
        original = _mod._default_runner
        _mod._default_runner = lambda: None  # simulate no adapter available
        try:
            token = reserve(self.store, self.did, "architect-agent")
            ok = dispatch(self.store, token, self.did, "architect-agent",
                          "do something", runner=None)
            self.assertFalse(ok)
            row = self.store.conn.execute(
                "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
            self.assertEqual(row["status"], "failed")
        finally:
            _mod._default_runner = original

    def test_dispatch_runner_exception_marks_failed(self):
        def bad_runner(demand_id, agent, task):
            raise RuntimeError("boom")

        token = reserve(self.store, self.did, "architect-agent")
        dispatch(self.store, token, self.did, "architect-agent", "task", runner=bad_runner)
        deadline = time.time() + 5
        while time.time() < deadline:
            row = self.store.conn.execute(
                "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
            if row and row["status"] == "failed":
                break
            time.sleep(0.05)
        row = self.store.conn.execute(
            "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
        self.assertEqual(row["status"], "failed")


class GateNextAgentTest(unittest.TestCase):
    def test_all_gates_mapped(self):
        for gate in ("prd", "trd", "summary", "plan_review"):
            self.assertIn(gate, GATE_NEXT_AGENT)

    def test_prd_maps_architect(self):
        self.assertEqual(GATE_NEXT_AGENT["prd"], "architect-agent")

    def test_trd_maps_planner(self):
        self.assertEqual(GATE_NEXT_AGENT["trd"], "planner-agent")

    def test_summary_maps_product(self):
        self.assertEqual(GATE_NEXT_AGENT["summary"], "product-agent")

    def test_plan_review_maps_architect(self):
        self.assertEqual(GATE_NEXT_AGENT["plan_review"], "architect-agent")


class AutoDispatchTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("p", str(self.home))
        self.did = self.svc.open_demand(pid, "T", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_no_dispatch_on_rejection(self):
        token = auto_dispatch_after_decision(
            self.store, self.did, "prd", "rejected", runner=lambda *a: True)
        self.assertIsNone(token)
        count = self.store.conn.execute(
            "SELECT count(*) FROM auto_sessions WHERE demand_id=?", (self.did,)).fetchone()[0]
        self.assertEqual(count, 0)

    def test_no_dispatch_for_unknown_gate(self):
        token = auto_dispatch_after_decision(
            self.store, self.did, "unknown_gate", "approved", runner=lambda *a: True)
        self.assertIsNone(token)

    def test_dispatch_on_approval_reserves_slot(self):
        dispatched = threading.Event()

        def fake_runner(demand_id, agent, task):
            dispatched.set()
            return True

        token = auto_dispatch_after_decision(
            self.store, self.did, "prd", "approved", runner=fake_runner)
        self.assertIsNotNone(token)
        row = self.store.conn.execute(
            "SELECT status, triggered_by_gate, agent FROM auto_sessions WHERE id=?",
            (token,)).fetchone()
        self.assertIsNotNone(row)
        self.assertIn(row["status"], ("reserved", "running", "done"))
        self.assertEqual(row["triggered_by_gate"], "prd")
        self.assertEqual(row["agent"], "architect-agent")
        dispatched.wait(timeout=5)

    def test_dispatch_demand_locked_suppressed(self):
        # Pre-lock the demand.
        reserve(self.store, self.did, "architect-agent")
        # auto_dispatch should return None gracefully (demand already locked).
        token = auto_dispatch_after_decision(
            self.store, self.did, "prd", "approved", runner=lambda *a: True)
        self.assertIsNone(token)

    def test_dispatch_quota_suppressed(self):
        # Fill quota.
        for i in range(3):
            fake_did = f"dem_quota{i:012d}"
            self.store.conn.execute(
                "INSERT INTO auto_sessions(id, demand_id, agent, token, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (f"asn_quota{i:012d}", fake_did, "x", f"tok{i}", "running", 1.0))
        self.store.conn.commit()
        token = auto_dispatch_after_decision(
            self.store, self.did, "prd", "approved",
            max_concurrent=3, runner=lambda *a: True)
        self.assertIsNone(token)


class BoardDecideAutoSessionTest(TempHome):
    """Smoke tests: board decide() triggers mode-B auto-session."""

    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("p", str(self.home))
        self.did = self.svc.open_demand(pid, "T", "operator")
        _demand_at_gate(self.svc, self.store, self.did, "prd_review")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_board_approve_triggers_auto_session(self):
        dispatched = threading.Event()

        import nowuseeme.auto_session as _mod
        original_dispatch = _mod.auto_dispatch_after_decision

        tokens = []

        def patched_dispatch(store, demand_id, gate, verdict, **kw):
            kw["runner"] = lambda *a: (dispatched.set() or True)
            t = original_dispatch(store, demand_id, gate, verdict, **kw)
            tokens.append(t)
            return t

        _mod.auto_dispatch_after_decision = patched_dispatch
        try:
            board.decide(self.svc, self.did, "prd", "approved", None, auto_session=True)
        finally:
            _mod.auto_dispatch_after_decision = original_dispatch

        self.assertTrue(len(tokens) > 0)
        self.assertIsNotNone(tokens[0])
        dispatched.wait(timeout=5)

        # Verify row in DB.
        row = self.store.conn.execute(
            "SELECT status, triggered_by_gate FROM auto_sessions WHERE demand_id=?",
            (self.did,)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["triggered_by_gate"], "prd")

    def test_board_reject_does_not_trigger_auto_session(self):
        board.decide(self.svc, self.did, "prd", "rejected", "not good", auto_session=True)
        count = self.store.conn.execute(
            "SELECT count(*) FROM auto_sessions WHERE demand_id=?", (self.did,)).fetchone()[0]
        self.assertEqual(count, 0)

    def test_board_approve_auto_session_false_skips(self):
        board.decide(self.svc, self.did, "prd", "approved", None, auto_session=False)
        count = self.store.conn.execute(
            "SELECT count(*) FROM auto_sessions WHERE demand_id=?", (self.did,)).fetchone()[0]
        self.assertEqual(count, 0)


class HeadlessSmokeTest(TempHome):
    """Full pipeline smoke: reserve -> dispatch (mocked) -> done."""

    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("p", str(self.home))
        self.did = self.svc.open_demand(pid, "Smoke test demand", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_full_pipeline_reaches_done(self):
        done_event = threading.Event()
        agent_calls = []

        def mock_headless(demand_id, agent, task):
            agent_calls.append({"demand_id": demand_id, "agent": agent, "task": task})
            done_event.set()
            return True

        # Reserve a slot.
        token = reserve(self.store, self.did, "architect-agent", triggered_by_gate="prd")
        row = self.store.conn.execute(
            "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
        self.assertEqual(row["status"], "reserved")

        # Dispatch with mock runner.
        ok = dispatch(self.store, token, self.did, "architect-agent",
                      "PRD approved, write TRD", runner=mock_headless)
        self.assertTrue(ok)

        done_event.wait(timeout=5)

        # Wait for status to reach 'done'.
        deadline = time.time() + 5
        while time.time() < deadline:
            row = self.store.conn.execute(
                "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
            if row and row["status"] == "done":
                break
            time.sleep(0.05)

        row = self.store.conn.execute(
            "SELECT status, finished_at FROM auto_sessions WHERE id=?", (token,)).fetchone()
        self.assertEqual(row["status"], "done")
        self.assertIsNotNone(row["finished_at"])

        # Runner was called with correct params.
        self.assertEqual(len(agent_calls), 1)
        self.assertEqual(agent_calls[0]["demand_id"], self.did)
        self.assertEqual(agent_calls[0]["agent"], "architect-agent")

    def test_demand_unlocked_after_done(self):
        done_event = threading.Event()

        def mock_runner(demand_id, agent, task):
            done_event.set()
            return True

        token = reserve(self.store, self.did, "architect-agent")
        dispatch(self.store, token, self.did, "architect-agent", "task", runner=mock_runner)
        done_event.wait(timeout=5)

        # Wait for 'done'.
        deadline = time.time() + 5
        while time.time() < deadline:
            row = self.store.conn.execute(
                "SELECT status FROM auto_sessions WHERE id=?", (token,)).fetchone()
            if row and row["status"] == "done":
                break
            time.sleep(0.05)

        # Demand is unlocked; can reserve again.
        token2 = reserve(self.store, self.did, "planner-agent")
        self.assertIsNotNone(token2)
