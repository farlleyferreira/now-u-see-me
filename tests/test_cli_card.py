"""Integration tests for `nusm card create|block|prioritize|move` (AD-07, AC-15)."""
import json
import unittest

from nowuseeme import cli, flow, paths
from nowuseeme.app import open_service
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


def _setup(svc):
    """Return (demand_id, card_id) for a minimal lean demand in execution."""
    pid = svc.register_project("demo", "/x")
    did = svc.open_demand(pid, "Test demand", "operator")
    svc.set_track(did, "lean", "product-agent", "test", set())
    svc.save_document(did, "summary", "# S", "product-agent")
    svc.advance_phase(did, "product-agent")   # -> summary_review
    svc.save_document(did, "summary", "# S", "product-agent")
    mid = svc.record_operator_message("approved", "s1", did)
    svc.decide(did, "summary", "approved", "operator", mid)
    svc.advance_phase(did, "product-agent")   # -> execution
    cid = svc.create_card(did, "task", "My task",
                          complexity="low", impact="low", risk="low",
                          justification="changes index.html")
    return did, cid


class CardCreateTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def test_card_create_subcommand(self):
        """nusm card create <demand_id> <title> creates a card and prints its id."""
        pid = self.svc.register_project("demo", "/x")
        did = self.svc.open_demand(pid, "Test", "operator")
        rc = cli.main(["card", "create", did, "New epic", "--level", "epic"])
        self.assertEqual(rc, 0)
        row = self.svc.store.conn.execute("SELECT * FROM cards WHERE demand_id=?", (did,)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["level"], "epic")
        self.assertEqual(row["title"], "New epic")

    def test_card_create_refused_missing_scores(self):
        """Creating a task without complexity/impact/risk -> refused with readable message, exit 3."""
        pid = self.svc.register_project("demo", "/x")
        did = self.svc.open_demand(pid, "Test", "operator")
        rc = cli.main(["card", "create", did, "Bad task", "--level", "task",
                       "--justification", "changes file.py"])
        self.assertEqual(rc, 3)

    def test_card_create_json_output(self):
        """nusm card create --json returns schema_version and card_id."""
        pid = self.svc.register_project("demo", "/x")
        did = self.svc.open_demand(pid, "Test", "operator")
        import io, sys
        buf = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            rc = cli.main(["card", "create", did, "Epic X", "--level", "epic", "--json"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["schema_version"], 1)
        self.assertIn("card_id", data)


class CardBlockTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()
        self.did, self.cid = _setup(self.svc)

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def test_card_block_subcommand(self):
        """nusm card block <card_id> sets blocked=1 on the card."""
        rc = cli.main(["card", "block", self.cid, "--reason", "waiting for infra"])
        self.assertEqual(rc, 0)
        row = self.svc.store.conn.execute("SELECT blocked FROM cards WHERE id=?", (self.cid,)).fetchone()
        self.assertEqual(row["blocked"], 1)

    def test_card_block_records_transition(self):
        """block_card records a 'blocked' transition in the transitions table."""
        cli.main(["card", "block", self.cid])
        rows = self.svc.store.conn.execute(
            "SELECT to_state FROM transitions WHERE card_id=? ORDER BY id DESC",
            (self.cid,)).fetchall()
        self.assertTrue(any(r["to_state"] == "blocked" for r in rows))

    def test_card_block_unknown_card(self):
        """Blocking a non-existent card -> refused (exit 3), no stack trace."""
        rc = cli.main(["card", "block", "tas_nonexistent"])
        self.assertEqual(rc, 3)

    def test_card_block_json_output(self):
        """nusm card block --json returns schema_version and blocked=True."""
        import io, sys
        buf = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            rc = cli.main(["card", "block", self.cid, "--json"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["schema_version"], 1)
        self.assertTrue(data["blocked"])


class CardPrioritizeTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()
        self.did, self.cid = _setup(self.svc)

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def test_card_prioritize_subcommand(self):
        """nusm card prioritize <card_id> <priority> sets the priority field."""
        rc = cli.main(["card", "prioritize", self.cid, "10"])
        self.assertEqual(rc, 0)
        row = self.svc.store.conn.execute("SELECT priority FROM cards WHERE id=?", (self.cid,)).fetchone()
        self.assertEqual(row["priority"], 10)

    def test_card_prioritize_zero(self):
        """Priority can be set to 0 (clears priority)."""
        cli.main(["card", "prioritize", self.cid, "5"])
        rc = cli.main(["card", "prioritize", self.cid, "0"])
        self.assertEqual(rc, 0)
        row = self.svc.store.conn.execute("SELECT priority FROM cards WHERE id=?", (self.cid,)).fetchone()
        self.assertEqual(row["priority"], 0)

    def test_card_prioritize_unknown_card(self):
        """Prioritizing a non-existent card -> refused (exit 3)."""
        rc = cli.main(["card", "prioritize", "tas_nonexistent", "5"])
        self.assertEqual(rc, 3)

    def test_card_prioritize_json_output(self):
        """nusm card prioritize --json returns schema_version and priority."""
        import io, sys
        buf = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            rc = cli.main(["card", "prioritize", self.cid, "7", "--json"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["priority"], 7)


class CardMoveTest(TempHome):
    def setUp(self):
        super().setUp()
        self.svc = open_service()
        self.did, self.cid = _setup(self.svc)

    def tearDown(self):
        self.svc.store.close()
        super().tearDown()

    def test_card_move_planned_to_dev(self):
        """Operator can move planned -> dev during execution."""
        rc = cli.main(["card", "move", self.cid, "dev"])
        self.assertEqual(rc, 0)
        row = self.svc.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (self.cid,)).fetchone()
        self.assertEqual(row["column_name"], "dev")

    def test_card_move_invalid_transition_refused(self):
        """Moving planned -> security (not allowed for operator) -> exit 3, readable error."""
        rc = cli.main(["card", "move", self.cid, "security"])
        self.assertEqual(rc, 3)

    def test_card_move_nonexistent_column_refused(self):
        """Moving to an unknown column -> exit 3, no stack trace."""
        rc = cli.main(["card", "move", self.cid, "nonsense"])
        self.assertEqual(rc, 3)

    def test_card_move_json_output(self):
        """nusm card move --json returns schema_version and to_column."""
        import io, sys
        buf = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            rc = cli.main(["card", "move", self.cid, "dev", "--json"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["to_column"], "dev")


if __name__ == "__main__":
    unittest.main()
