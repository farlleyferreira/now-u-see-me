"""CARD-QA-CRITERIA-DONE: qa may close an open criterion on a done card, and nothing else."""
import subprocess
import unittest

from nowuseeme import flow, paths
from nowuseeme.adapters import hermes
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store
from tests.support import TempHome


class QaDoneCriterionTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.did = self.svc.open_demand(self.svc.register_project("p", str(self.home / "repo")), "t", "operator")
        self.to_execution()

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def to_execution(self):
        self.svc.set_track(self.did, "lean", "product-agent", "small", set())
        self.svc.save_document(self.did, "summary", "# s", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "# s", "product-agent")
        mid = self.svc.record_operator_message("aprovo", "s", self.did)
        self.svc.decide(self.did, "summary", "approved", "operator", mid)
        self.svc.advance_phase(self.did, "product-agent")

    def col(self, card):
        return self.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (card,)).fetchone()[0]

    def done_card(self, open_criterion=False):
        card = self.svc.create_card(self.did, "task", "done card", assignee="developer-agent",
                                    complexity="low", impact="low", risk="low", justification="changes foo.py")
        crit = self.svc.add_criterion(self.did, "prd", "works", card_id=card, actor="planner-agent")
        self.svc.move_card(card, "dev", actor="developer-agent")
        self.svc.add_evidence(self.did, "commit", "diff", card_id=card, commit_sha="abc1234",
                              author="developer-agent")
        self.svc.move_card(card, "security", actor="developer-agent")
        self.svc.add_evidence(self.did, "security_scan", "ok", card_id=card, author="security-agent")
        self.svc.move_card(card, "qa", actor="security-agent")
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=card, author="qa-agent")
        self.svc.set_criterion(crit, "verified", ev, actor="qa-agent")
        self.svc.move_card(card, "validation", actor="qa-agent")
        self.svc.add_evidence(self.did, "product_validation", "ok", card_id=card, author="product-agent")
        self.svc.move_card(card, "done", actor="product-agent")
        self.assertEqual(self.col(card), "done")
        open_crit = None
        if open_criterion:
            open_crit = self.svc.add_criterion(self.did, "prd", "post-done open criterion", card_id=card, actor="planner-agent")
        return card, open_crit

    def test_qa_cannot_add_or_reopen_criteria_on_done_card(self):
        card, _ = self.done_card(open_criterion=True)
        with self.assertRaises(Refused):
            self.svc.add_criterion(self.did, "prd", "new", card_id=card, actor="qa-agent")
        verified = self.store.conn.execute("SELECT id FROM criteria WHERE card_id=? AND status='verified'", (card,)).fetchone()[0]
        with self.assertRaises(Refused):
            self.svc.set_criterion(verified, "open", None, actor="qa-agent")

    def test_qa_refused_on_done_card_without_open_criteria(self):
        card, _ = self.done_card(open_criterion=False)
        with self.assertRaises(Refused) as cm:
            self.svc.check_turn(self.did, "qa-agent", card)
        self.assertEqual(cm.exception.code, "wrong_column")

    def test_qa_allowed_on_done_card_with_open_criterion(self):
        card, _ = self.done_card(open_criterion=True)
        self.svc.check_turn(self.did, "qa-agent", card)  # no Refused
        calls = []
        res = hermes.run_agent(self.svc, self.did, "qa-agent", "close the open criterion", card,
                               cwd=str(self.home), runner=lambda cmd, **kw: (
                                   calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "ok", "")))
        self.assertTrue(res["ok"])
        self.assertEqual(len(calls), 1)

    def test_set_criterion_with_test_result_evidence_works_on_done_card(self):
        card, open_crit = self.done_card(open_criterion=True)
        self.svc.check_turn(self.did, "qa-agent", card)
        ev = self.svc.add_evidence(self.did, "test_result", "verified now", card_id=card, author="qa-agent")
        self.svc.set_criterion(open_crit, "verified", ev, actor="qa-agent")
        row = self.store.conn.execute("SELECT status, evidence_id FROM criteria WHERE id=?",
                                      (open_crit,)).fetchone()
        self.assertEqual(tuple(row), ("verified", ev))

    def test_done_card_cannot_be_moved_in_qa_turn(self):
        card, _ = self.done_card(open_criterion=True)
        self.svc.check_turn(self.did, "qa-agent", card)
        for to_column in ("planned", "dev", "security", "qa", "validation", "done"):
            with self.subTest(to_column=to_column):
                with self.assertRaises(Refused) as cm:
                    self.svc.move_card(card, to_column, actor="qa-agent")
                self.assertEqual(cm.exception.code, "illegal_move")
                self.assertEqual(self.col(card), "done")

    def test_other_agents_still_refused_on_done_card(self):
        card, _ = self.done_card(open_criterion=True)
        for agent in ("developer-agent", "security-agent"):
            with self.subTest(agent=agent):
                with self.assertRaises(Refused) as cm:
                    self.svc.check_turn(self.did, agent, card)
                self.assertEqual(cm.exception.code, "wrong_column")

    def test_failed_criterion_does_not_allow_qa_on_done_card(self):
        card, open_crit = self.done_card(open_criterion=True)
        self.svc.set_criterion(open_crit, "failed", None, actor="qa-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.check_turn(self.did, "qa-agent", card)
        self.assertEqual(cm.exception.code, "wrong_column")


if __name__ == "__main__":
    unittest.main()
