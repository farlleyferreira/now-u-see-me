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
        self.svc.save_document(self.did, "summary", "# Summary\nlogin by e-mail", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "# Summary\nlogin by e-mail", "product-agent")
        mid = self.svc.record_operator_message("ok, keep old endpoint", "s", self.did)
        self.svc.decide(self.did, "summary", "approved_with_condition", "operator", mid, condition="keep old endpoint")
        self.svc.advance_phase(self.did, "product-agent")
        self.card = self.svc.create_card(self.did, "task", "Endpoint", assignee="developer-agent",
                                         complexity="low", impact="low", risk="low",
                                         justification="changes login endpoint in app.py")
        self.svc.add_criterion(self.did, "prd", "401 on bad password", card_id=self.card, actor="planner-agent")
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

    def test_project_cards_listed_without_card_id_and_task_flag(self):
        epic = self.svc.create_card(self.did, "epic", "Auth")
        eval_card = self.svc.create_card(self.did, "task", "Evaluate auth", parent_id=epic, assignee="scout-agent",
                                         complexity="low", impact="low", risk="low", justification="reads app.py",
                                         is_evaluation=True)
        p = context.build(self.store, self.did, "manager-agent")
        cards = {c["id"]: c for c in p["project"]["cards"]}
        self.assertEqual(set(cards), {self.card, epic, eval_card})
        expected = {"id", "title", "level", "column_name", "assignee", "complexity", "impact", "risk",
                    "justification", "is_evaluation", "parent_id"}
        for card in cards.values():
            self.assertEqual(set(card), expected)
        self.assertIs(cards[eval_card]["is_evaluation"], True)
        self.assertEqual(cards[eval_card]["parent_id"], epic)
        self.assertIsNone(cards[self.card]["parent_id"])
        self.assertIs(cards[self.card]["is_evaluation"], False)
        self.assertEqual((cards[self.card]["title"], cards[self.card]["assignee"],
                          cards[self.card]["justification"]),
                         ("Endpoint", "developer-agent", "changes login endpoint in app.py"))
        p_eval = context.build(self.store, self.did, "developer-agent", eval_card)
        self.assertIs(p_eval["task"]["card"]["is_evaluation"], True)
        p_plain = context.build(self.store, self.did, "developer-agent", self.card)
        self.assertIs(p_plain["task"]["card"]["is_evaluation"], False)


if __name__ == "__main__":
    unittest.main()
