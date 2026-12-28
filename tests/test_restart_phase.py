"""Tests for nusm_restart_phase: service, MCP tool, and CLI subcommand (AC-03)."""
import io
import json
import unittest

from nowuseeme import flow, paths
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store
from tests.support import TempHome


class RestartPhaseBase(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.pid = self.svc.register_project("demo", str(self.home / "repo"))
        self.did = self.svc.open_demand(self.pid, "Restart test demand", author="operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def phase(self):
        return self.store.conn.execute(
            "SELECT phase FROM demands WHERE id=?", (self.did,)
        ).fetchone()[0]

    def approve(self, gate):
        self.svc.save_document(self.did, gate, f"# {gate}\nbody", author="product-agent")
        mid = self.svc.record_operator_message(
            f"I approve the {gate}", session_id="s1", demand_id=self.did
        )
        self.svc.decide(self.did, gate, "approved", actor="operator", message_id=mid)

    def advance_to_planning(self):
        """Bring demand to 'planning' via standard track."""
        self.svc.set_track(self.did, "standard", actor="product-agent", reason="full", risk_flags=set())
        self.svc.save_document(self.did, "prd", "# PRD\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> prd_review
        self.approve("prd")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> assessment
        self.svc.advance_phase(self.did, actor="product-agent")  # -> trd_draft
        self.svc.advance_phase(self.did, actor="product-agent")  # -> trd_review
        self.approve("trd")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> planning


class RestartPhaseRollbackTest(RestartPhaseBase):
    """Core rollback: phase returns to the previous phase."""

    def test_rollback_one_phase(self):
        """After advancing interview -> prd_review, restart_phase returns to interview."""
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")  # interview -> summary_review
        self.assertEqual(self.phase(), "summary_review")

        prev = self.svc.restart_phase(self.did, actor="manager-agent")

        self.assertEqual(prev, "interview")
        self.assertEqual(self.phase(), "interview")

    def test_rollback_standard_planning_to_trd_review(self):
        """Restart from planning goes back to trd_review."""
        self.advance_to_planning()
        self.assertEqual(self.phase(), "planning")

        prev = self.svc.restart_phase(self.did, actor="manager-agent")

        self.assertEqual(prev, "trd_review")
        self.assertEqual(self.phase(), "trd_review")

    def test_rollback_twice(self):
        """Two consecutive restarts walk back two phases."""
        self.advance_to_planning()  # planning
        self.svc.restart_phase(self.did, actor="manager-agent")  # -> trd_review
        self.svc.restart_phase(self.did, actor="manager-agent")  # -> trd_draft
        self.assertEqual(self.phase(), "trd_draft")


class RestartPhaseJournalTest(RestartPhaseBase):
    """Journal entry {type:restart_phase, from, actor, ts} written to transitions."""

    def test_journal_entry_written(self):
        """A transition row with reason=restart_phase is recorded."""
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> summary_review

        self.svc.restart_phase(self.did, actor="manager-agent")

        row = self.store.conn.execute(
            "SELECT from_state, to_state, actor, reason FROM transitions "
            "WHERE demand_id=? AND reason='restart_phase' ORDER BY id DESC LIMIT 1",
            (self.did,),
        ).fetchone()
        self.assertIsNotNone(row, "restart_phase transition row not found")
        self.assertEqual(row["from_state"], "summary_review")
        self.assertEqual(row["to_state"], "interview")
        self.assertEqual(row["actor"], "manager-agent")
        self.assertEqual(row["reason"], "restart_phase")


class RestartPhaseGuardTest(RestartPhaseBase):
    """Enforcement rules: manager-only, open-only, no-history."""

    def test_non_manager_refused(self):
        """Only manager-agent may restart a phase."""
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")

        for actor in ("product-agent", "developer-agent", "operator", "qa-agent"):
            with self.subTest(actor=actor):
                with self.assertRaises(Refused) as cm:
                    self.svc.restart_phase(self.did, actor=actor)
                self.assertEqual(cm.exception.code, "manager_only")

    def test_no_history_refused_at_first_phase(self):
        """Cannot restart when still in interview (first phase, no prior transition)."""
        with self.assertRaises(Refused) as cm:
            self.svc.restart_phase(self.did, actor="manager-agent")
        self.assertEqual(cm.exception.code, "no_history")

    def test_closed_demand_refused(self):
        """restart_phase is refused if the demand is not open."""
        # bring to ready_for_merge via lean track (simplest path)
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> summary_review
        self.approve("summary")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> execution
        # advance out of execution requires all tasks done; force status directly for this guard test
        self.store.conn.execute(
            "UPDATE demands SET status='ready_for_merge', phase='ready_for_merge' WHERE id=?", (self.did,)
        )
        with self.assertRaises(Refused) as cm:
            self.svc.restart_phase(self.did, actor="manager-agent")
        self.assertEqual(cm.exception.code, "demand_closed")


class RestartPhaseMCPTest(RestartPhaseBase):
    """MCP tool nusm_restart_phase wired through mcp_server.call()."""

    def test_mcp_tool_registered(self):
        from nowuseeme.mcp_server import TOOLS
        self.assertIn("nusm_restart_phase", TOOLS)
        desc, schema = TOOLS["nusm_restart_phase"]
        self.assertIn("demand_id", schema["required"])
        self.assertIn("actor", schema["required"])

    def test_mcp_call_returns_phase(self):
        from nowuseeme import mcp_server
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> summary_review

        result = mcp_server.call(self.svc, "nusm_restart_phase",
                                 {"demand_id": self.did, "actor": "manager-agent"})
        self.assertEqual(result["phase"], "interview")

    def test_mcp_refused_non_manager(self):
        from nowuseeme import mcp_server
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")

        with self.assertRaises(Refused):
            mcp_server.call(self.svc, "nusm_restart_phase",
                            {"demand_id": self.did, "actor": "product-agent"})


class RestartPhaseCLITest(RestartPhaseBase):
    """CLI subcommand `restart-phase` integration."""

    def test_cli_restart_phase_success(self):
        from nowuseeme.cli import main
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        self.store.close()  # CLI opens its own connection

        rc = main(["restart-phase", self.did, "--actor", "manager-agent"])
        self.assertEqual(rc, 0)

        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.assertEqual(self.phase(), "interview")

    def test_cli_restart_phase_json_output(self):
        from nowuseeme.cli import main
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        self.store.close()

        import io, sys
        buf = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            rc = main(["restart-phase", self.did, "--actor", "manager-agent", "--json"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["phase"], "interview")
        self.assertEqual(data["demand_id"], self.did)

    def test_cli_refused_non_manager_exits_3(self):
        from nowuseeme.cli import main
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        self.store.close()

        rc = main(["restart-phase", self.did, "--actor", "product-agent"])
        self.assertEqual(rc, 3)


if __name__ == "__main__":
    unittest.main()
