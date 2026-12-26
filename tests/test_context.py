import unittest

from nowuseeme import context, flow, paths
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class ContextTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(pid, "Login", "operator")
        self.svc.set_track(self.did, "lean", "product-agent", "small", set())
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "# Summary\nlogin by e-mail", "product-agent")
        mid = self.svc.record_operator_message("ok, keep old endpoint", "s", self.did)
        self.svc.decide(self.did, "summary", "approved_with_condition", "operator", mid, condition="keep old endpoint")
        self.svc.advance_phase(self.did, "product-agent")
        self.card = self.svc.create_card(self.did, "task", "Endpoint", assignee="developer-agent",
                                         complexity="low", impact="low", risk="low")
        self.svc.add_criterion(self.did, "prd", "401 on bad password", card_id=self.card)
        self.svc.post(self.did, "planner-agent", "@developer-agent please start the endpoint")
        self.svc.post(self.did, "planner-agent", "@qa-agent prepare tests")
        self.svc.add_evidence(self.did, "commit", "very long diff " * 1000, card_id=self.card, commit_sha="abc", author="developer-agent")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_layers_order_stable(self):
        p = context.build(self.store, self.did, "developer-agent", self.card, profile_text="You are the dev.")
        self.assertEqual(list(p), ["fixed", "project", "task", "recent", "refs"])
        text = context.render(p)
        self.assertLess(text.index("# Fixed"), text.index("# Project"))
        self.assertLess(text.index("# Project"), text.index("# Task"))
        self.assertLess(text.index("# Task"), text.index("# Recent thread"))

    def test_recent_filters_mentions(self):
        p = context.build(self.store, self.did, "developer-agent", self.card)
        texts = [m["text"] for m in p["recent"]]
        self.assertIn("@developer-agent please start the endpoint", texts)
        self.assertNotIn("@qa-agent prepare tests", texts)
        self.assertIn("ok, keep old endpoint", texts)  # operator messages always visible

    def test_conditions_injected(self):
        p = context.build(self.store, self.did, "developer-agent", self.card)
        self.assertEqual(p["task"]["conditions"], ["keep old endpoint"])
        self.assertEqual(p["task"]["criteria"][0]["text"], "401 on bad password")

    def test_refs_not_content(self):
        p = context.build(self.store, self.did, "developer-agent", self.card)
        self.assertNotIn("very long diff", context.render(p))
        self.assertEqual(p["refs"][0]["kind"], "commit")


if __name__ == "__main__":
    unittest.main()
