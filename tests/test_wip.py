"""Tests for AD-08: WIP limit + card dependencies (schema M-02 / M-03)."""
import json
import unittest

from nowuseeme import flow, paths
from nowuseeme import context as ctx
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store, SCHEMA_VERSION
from tests.support import TempHome


class WipBase(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load(), global_wip_limit=10)
        self.pid = self.svc.register_project("demo", str(self.home / "repo"))
        self.did = self.svc.open_demand(self.pid, "Login by e-mail", author="operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def to_execution(self):
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> summary_review
        mid = self.svc.record_operator_message("I approve", session_id="s1", demand_id=self.did)
        self.svc.decide(self.did, "summary", "approved", actor="operator", message_id=mid)
        self.svc.advance_phase(self.did, actor="product-agent")  # -> execution

    def make_task(self, title="Task"):
        return self.svc.create_card(self.did, "task", title, assignee="developer-agent",
                                    complexity="low", impact="low", risk="low",
                                    justification="needed")


class SchemaVersionTest(WipBase):
    def test_schema_version_is_6(self):
        self.assertGreaterEqual(SCHEMA_VERSION, 6)

    def test_demands_has_wip_limit_column(self):
        row = self.store.conn.execute("SELECT wip_limit FROM demands WHERE id=?", (self.did,)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], 3)  # default

    def test_card_deps_table_exists(self):
        self.store.conn.execute("SELECT card_id, depends_on FROM card_deps LIMIT 1").fetchall()


class WipLimitTest(WipBase):
    def setUp(self):
        super().setUp()
        self.to_execution()

    def test_move_to_dev_allowed_below_limit(self):
        cid = self.make_task()
        self.svc.move_card(cid, "dev", "developer-agent")  # 1st card in dev, limit=3: OK

    def test_wip_limit_reached_refuses_move(self):
        # Fill 3 cards into dev (default demand wip_limit=3)
        cards = [self.make_task(f"T{i}") for i in range(4)]
        for cid in cards[:3]:
            self.svc.move_card(cid, "dev", "developer-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(cards[3], "dev", "developer-agent")
        self.assertEqual(cm.exception.code, "wip_limit_reached")

    def test_global_wip_limit_takes_precedence_when_lower(self):
        # global_wip_limit=2 < demand.wip_limit=3
        svc2 = Service(self.store, flow.load(), global_wip_limit=2)
        c1 = self.make_task("T1")
        c2 = self.make_task("T2")
        c3 = self.make_task("T3")
        svc2.move_card(c1, "dev", "developer-agent")
        svc2.move_card(c2, "dev", "developer-agent")
        with self.assertRaises(Refused) as cm:
            svc2.move_card(c3, "dev", "developer-agent")
        self.assertEqual(cm.exception.code, "wip_limit_reached")

    def test_wip_limit_resets_after_card_leaves_dev(self):
        cards = [self.make_task(f"T{i}") for i in range(4)]
        for cid in cards[:3]:
            self.svc.move_card(cid, "dev", "developer-agent")
        # Move first out of dev
        self.svc.add_evidence(self.did, "commit", b"sha1" * 10, card_id=cards[0], commit_sha="a" * 40,
                               author="developer-agent")
        self.svc.move_card(cards[0], "security", "developer-agent")
        # Now 2 in dev; 4th card can enter
        self.svc.move_card(cards[3], "dev", "developer-agent")


class CardDepTest(WipBase):
    def setUp(self):
        super().setUp()
        self.to_execution()
        self.c1 = self.make_task("Alpha")
        self.c2 = self.make_task("Beta")

    def test_add_dep_records_in_db(self):
        self.svc.add_card_dep(self.c2, self.c1)
        row = self.store.conn.execute(
            "SELECT depends_on FROM card_deps WHERE card_id=?", (self.c2,)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], self.c1)

    def test_self_dependency_refused(self):
        with self.assertRaises(Refused) as cm:
            self.svc.add_card_dep(self.c1, self.c1)
        self.assertEqual(cm.exception.code, "invalid")

    def test_cycle_detection(self):
        self.svc.add_card_dep(self.c2, self.c1)  # c2 -> c1
        with self.assertRaises(Refused) as cm:
            self.svc.add_card_dep(self.c1, self.c2)  # would create c1->c2->c1
        self.assertEqual(cm.exception.code, "cycle")

    def test_cross_demand_dep_refused(self):
        did2 = self.svc.open_demand(self.pid, "Other demand", author="operator")
        c3 = self.svc.create_card(did2, "task", "Other", assignee="developer-agent",
                                   complexity="low", impact="low", risk="low", justification="x")
        with self.assertRaises(Refused) as cm:
            self.svc.add_card_dep(self.c1, c3)
        self.assertEqual(cm.exception.code, "invalid")

    def test_context_hides_planned_card_with_unsatisfied_dep(self):
        self.svc.add_card_dep(self.c2, self.c1)
        # c1 is planned (not done): c2 should be hidden
        packet = ctx.build(self.store, self.did, "manager-agent")
        ids = [c["id"] for c in packet["project"]["cards"]]
        self.assertIn(self.c1, ids)       # c1 itself is visible (no deps)
        self.assertNotIn(self.c2, ids)    # c2 blocked by unsatisfied dep on c1

    def test_context_shows_planned_card_once_dep_is_done(self):
        self.svc.add_card_dep(self.c2, self.c1)
        # Move c1 all the way to done
        self.svc.move_card(self.c1, "dev", "developer-agent")
        self.svc.add_evidence(self.did, "commit", b"sha" * 14, card_id=self.c1, commit_sha="b" * 40,
                               author="developer-agent")
        self.svc.move_card(self.c1, "security", "developer-agent")
        self.svc.add_evidence(self.did, "security_scan", b"ok", card_id=self.c1, author="security-agent")
        self.svc.move_card(self.c1, "qa", "security-agent")
        crit_id = self.svc.add_criterion(self.did, "prd", "it works", card_id=self.c1, actor="planner-agent")
        ev_id = self.svc.add_evidence(self.did, "test_result", b"pass", card_id=self.c1, author="qa-agent")
        self.svc.set_criterion(crit_id, "verified", ev_id, "qa-agent")
        self.svc.move_card(self.c1, "validation", "qa-agent")
        self.svc.add_evidence(self.did, "product_validation", b"ok", card_id=self.c1, author="product-agent")
        self.svc.move_card(self.c1, "done", "product-agent")
        # Now c2 should appear in context
        packet = ctx.build(self.store, self.did, "manager-agent")
        ids = [c["id"] for c in packet["project"]["cards"]]
        self.assertIn(self.c2, ids)

    def test_non_planned_card_with_dep_still_visible(self):
        """A card already in dev stays visible even if it has an unsatisfied dep."""
        self.svc.add_card_dep(self.c2, self.c1)
        self.svc.move_card(self.c2, "dev", "developer-agent")  # dep not done yet, but already in dev
        packet = ctx.build(self.store, self.did, "manager-agent")
        ids = [c["id"] for c in packet["project"]["cards"]]
        self.assertIn(self.c2, ids)  # c2 is in dev, not planned, so visible


class GlobalConfigTest(TempHome):
    """global_wip_limit is read from config.json by app.open_service()."""

    def test_config_json_global_wip_limit(self):
        cfg_path = paths.data_dir() / "config.json"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps({"global_wip_limit": 7}), encoding="utf-8")
        from nowuseeme.app import load_config
        cfg = load_config()
        self.assertEqual(cfg.get("global_wip_limit"), 7)


if __name__ == "__main__":
    unittest.main()
