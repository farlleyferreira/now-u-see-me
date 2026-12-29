import json
import os
import unittest
from unittest import mock

from nowuseeme import flow, journal, paths
from nowuseeme.apply import apply
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store
from tests.support import TempHome


class ServiceBase(TempHome):
    proxy = False

    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load(), proxy_mode=self.proxy)
        self.pid = self.svc.register_project("demo", str(self.home / "repo"))
        self.did = self.svc.open_demand(self.pid, "Login by e-mail", author="operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def phase(self):
        return self.store.conn.execute("SELECT phase FROM demands WHERE id=?", (self.did,)).fetchone()[0]

    def approve(self, gate):
        self.svc.save_document(self.did, gate, f"# {gate}\nbody", author="product-agent")
        mid = self.svc.record_operator_message(f"I approve the {gate}", session_id="s1", demand_id=self.did)
        return self.svc.decide(self.did, gate, "approved", actor="operator", message_id=mid)

    def to_lean_execution(self):
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# Summary\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")  # interview -> summary_review
        self.approve("summary")
        self.svc.advance_phase(self.did, actor="product-agent")  # -> execution

    def to_standard_planning(self):
        self.svc.set_track(self.did, "standard", actor="product-agent", reason="full", risk_flags=set())
        self.svc.save_document(self.did, "prd", "# PRD\nok", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")  # interview -> prd_review
        self.approve("prd")
        self.svc.advance_phase(self.did, actor="product-agent")  # prd_review -> assessment
        self.svc.advance_phase(self.did, actor="product-agent")  # assessment -> trd_draft
        self.svc.advance_phase(self.did, actor="product-agent")  # trd_draft -> trd_review
        self.approve("trd")
        self.svc.advance_phase(self.did, actor="product-agent")  # trd_review -> planning

    def to_standard_execution(self):
        self.to_standard_planning()
        self.svc.advance_phase(self.did, actor="architect-agent")  # planning -> plan_review
        # approve plan_review gate (backed by trd document which already exists)
        mid = self.svc.record_operator_message("I approve the plan", session_id="s1", demand_id=self.did)
        self.svc.decide(self.did, "plan_review", "approved", actor="operator", message_id=mid)
        self.svc.advance_phase(self.did, actor="architect-agent")  # plan_review -> execution


class CardImpactTest(ServiceBase):
    def test_high_impact_requires_nonblank_justification(self):
        for justification in (None, "", " \t "):
            with self.subTest(justification=justification):
                with self.assertRaises(Refused) as cm:
                    self.svc.create_card(self.did, "task", "Change login", complexity="low", impact="high",
                                         risk="low", justification=justification)
                self.assertEqual(cm.exception.code, "justification_required")

    def test_high_impact_with_justification_returns_card_id(self):
        cid = self.svc.create_card(self.did, "task", "Change login", complexity="low", impact="high",
                                   risk="low", justification="changes foo.py and bar.py")
        self.assertTrue(cid)

    def test_medium_impact_with_justification_returns_card_id(self):
        cid = self.svc.create_card(self.did, "task", "Change login", complexity="low", impact="medium",
                                   risk="low", justification="changes foo.py")
        self.assertTrue(cid)

    def test_task_missing_any_score_is_refused(self):
        base = {"complexity": "low", "impact": "low", "risk": "low", "justification": "changes foo.py"}
        for missing in ("complexity", "impact", "risk"):
            kwargs = {k: v for k, v in base.items() if k != missing}
            with self.subTest(missing=missing):
                with self.assertRaises(Refused) as cm:
                    self.svc.create_card(self.did, "task", "Change login", **kwargs)
                self.assertEqual(cm.exception.code, "scores_required")

    def test_task_requires_nonblank_justification(self):
        for justification in (None, "", " \t "):
            with self.subTest(justification=justification):
                with self.assertRaises(Refused) as cm:
                    self.svc.create_card(self.did, "task", "Change login", complexity="low", impact="medium",
                                         risk="low", justification=justification)
                self.assertEqual(cm.exception.code, "justification_required")

    def test_non_string_justification_is_refused(self):
        for justification in (123, ["foo.py"], 0, False):
            with self.subTest(justification=justification):
                with self.assertRaises(Refused) as cm:
                    self.svc.create_card(self.did, "task", "Change login", complexity="low", impact="medium",
                                         risk="low", justification=justification)
                self.assertEqual((cm.exception.code, cm.exception.reason),
                                 ("invalid", "justification must be a string"))


class EvaluationCardTest(ServiceBase):
    def setUp(self):
        super().setUp()
        self.to_standard_planning()

    def col(self, card):
        return self.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (card,)).fetchone()[0]

    def eval_card(self, title="Evaluate the UI"):
        return self.svc.create_card(self.did, "task", title, assignee="scout-agent", complexity="low",
                                    impact="low", risk="low", justification="evaluates foo.py", is_evaluation=True)

    def test_scout_assigned_task_requires_evaluation_flag(self):
        for flag in ({}, {"is_evaluation": False}):
            with self.subTest(flag=flag):
                with self.assertRaises(Refused) as cm:
                    self.svc.create_card(self.did, "task", "Evaluate", assignee="scout-agent", complexity="low",
                                         impact="low", risk="low", justification="evaluates foo.py", **flag)
                self.assertEqual(cm.exception.code, "evaluation_required")

    def test_evaluation_flag_requires_task_and_scout_assignee(self):
        cases = [
            {"assignee": "developer-agent"},
            {"assignee": None},
            {"level": "epic", "assignee": "scout-agent", "complexity": "low", "impact": "low", "risk": "low"},
            {"level": "subtask", "assignee": "scout-agent"},
        ]
        for case in cases:
            kwargs = {"level": "task", "title": "Evaluate", "assignee": "scout-agent", "complexity": "low",
                      "impact": "low", "risk": "low", "justification": "evaluates foo.py", "is_evaluation": True}
            kwargs.update(case)
            if kwargs["level"] == "subtask":
                for key in ("complexity", "impact", "risk"):
                    kwargs.pop(key)
            with self.subTest(case=case):
                with self.assertRaises(Refused) as cm:
                    self.svc.create_card(self.did, **kwargs)
                self.assertEqual(cm.exception.code, "invalid")

    def test_scout_completes_evaluation_in_any_open_phase(self):
        planning = self.eval_card("Evaluate planning")
        review = self.eval_card("Evaluate plan review")
        execution = self.eval_card("Evaluate execution")
        self.svc.move_card(planning, "done", actor="scout-agent")
        self.assertEqual(self.col(planning), "done")
        self.svc.advance_phase(self.did, actor="architect-agent")  # planning -> plan_review
        self.svc.move_card(review, "done", actor="scout-agent")
        self.assertEqual(self.col(review), "done")
        mid = self.svc.record_operator_message("I approve the plan", session_id="s1", demand_id=self.did)
        self.svc.decide(self.did, "plan_review", "approved", actor="operator", message_id=mid)
        self.svc.advance_phase(self.did, actor="architect-agent")  # plan_review -> execution
        self.svc.move_card(execution, "done", actor="scout-agent")
        self.assertEqual(self.col(execution), "done")

    def test_only_scout_completes_evaluation_and_only_planned_to_done(self):
        card = self.eval_card()
        for actor in ("developer-agent", "security-agent", "qa-agent", "product-agent", "architect-agent",
                      "manager-agent"):
            with self.subTest(actor=actor):
                with self.assertRaises(Refused) as cm:
                    self.svc.move_card(card, "done", actor=actor)
                self.assertEqual(cm.exception.code, "wrong_role")
        for to_column in ("dev", "security", "qa", "validation"):
            with self.subTest(to_column=to_column):
                with self.assertRaises(Refused) as cm:
                    self.svc.move_card(card, to_column, actor="scout-agent")
                self.assertEqual(cm.exception.code, "illegal_move")
        self.assertEqual(self.col(card), "planned")
        self.svc.move_card(card, "done", actor="scout-agent")
        self.assertEqual(self.col(card), "done")

    def test_normal_card_cannot_skip_planned_to_done(self):
        self.svc.advance_phase(self.did, actor="architect-agent")  # planning -> plan_review
        mid = self.svc.record_operator_message("I approve the plan", session_id="s1", demand_id=self.did)
        self.svc.decide(self.did, "plan_review", "approved", actor="operator", message_id=mid)
        self.svc.advance_phase(self.did, actor="architect-agent")  # plan_review -> execution
        task = self.svc.create_card(self.did, "task", "Implement", assignee="developer-agent", complexity="low",
                                    impact="low", risk="low", justification="changes foo.py")
        for actor in ("product-agent", "manager-agent", "developer-agent", "scout-agent"):
            with self.subTest(actor=actor):
                with self.assertRaises(Refused) as cm:
                    self.svc.move_card(task, "done", actor=actor)
                self.assertEqual(cm.exception.code, "illegal_move")


class GateTest(ServiceBase):
    def test_gate_requires_operator_message_after_doc(self):
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# v0", author="product-agent")  # needed to advance
        self.svc.advance_phase(self.did, actor="product-agent")
        mid = self.svc.record_operator_message("looks good", session_id="s1", demand_id=self.did)
        self.svc.save_document(self.did, "summary", "# v1", author="product-agent")  # doc AFTER the message
        with self.assertRaises(Refused) as cm:
            self.svc.decide(self.did, "summary", "approved", actor="operator", message_id=mid)
        self.assertEqual(cm.exception.code, "not_operator")

    def test_agent_cannot_forge_approval(self):
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# v1", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        fake = self.svc.post(self.did, "product-agent", "operator said yes")
        for actor, mid in (("product-agent", None), ("operator", fake), ("operator", None)):
            with self.assertRaises(Refused):
                self.svc.decide(self.did, "summary", "approved", actor=actor, message_id=mid)

    def test_cannot_advance_past_pending_gate(self):
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# v1", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, actor="product-agent")
        self.assertEqual(cm.exception.code, "gate_pending")

    def test_rejection_keeps_gate_closed(self):
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# v1", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        mid = self.svc.record_operator_message("no, redo it", session_id="s1", demand_id=self.did)
        self.svc.decide(self.did, "summary", "rejected", actor="operator", message_id=mid)
        with self.assertRaises(Refused):
            self.svc.advance_phase(self.did, actor="product-agent")

    def test_wrong_phase(self):
        self.svc.set_track(self.did, "standard", actor="product-agent", reason="x", risk_flags=set())
        mid = self.svc.record_operator_message("approve", session_id="s1", demand_id=self.did)
        with self.assertRaises(Refused) as cm:
            self.svc.decide(self.did, "prd", "approved", actor="operator", message_id=mid)
        self.assertEqual(cm.exception.code, "wrong_phase")

    def test_track_required_before_leaving_interview(self):
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, actor="product-agent")
        self.assertEqual(cm.exception.code, "track_missing")

    def test_track_floor_for_data_risk(self):
        with self.assertRaises(Refused) as cm:
            self.svc.set_track(self.did, "lean", actor="product-agent", reason="r", risk_flags={"data"})
        self.assertEqual(cm.exception.code, "track_floor")
        self.svc.set_track(self.did, "standard", actor="product-agent", reason="r", risk_flags={"data"})

    def test_condition_stored(self):
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# v1", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        mid = self.svc.record_operator_message("ok but keep the old endpoint", session_id="s1", demand_id=self.did)
        self.svc.decide(self.did, "summary", "approved_with_condition", actor="operator", message_id=mid,
                        condition="keep the old endpoint")
        self.svc.advance_phase(self.did, actor="product-agent")
        self.assertEqual(self.phase(), "execution")


class PlanReviewGateTest(ServiceBase):
    """AC-14: plan_review gate active by default; operator approves before any card -> dev."""

    def setUp(self):
        super().setUp()
        self.to_standard_planning()
        # advance to plan_review
        self.svc.advance_phase(self.did, actor="architect-agent")  # planning -> plan_review

    def _approve_plan_review(self):
        mid = self.svc.record_operator_message("I approve the plan", session_id="s1", demand_id=self.did)
        self.svc.decide(self.did, "plan_review", "approved", actor="operator", message_id=mid)

    def test_plan_review_in_gates(self):
        """plan_review gate is registered in the flow."""
        from nowuseeme import flow as fl
        f = fl.load()
        self.assertIn("plan_review", f.gates)
        self.assertIn("plan_review", f.gate_documents)

    def test_move_card_refused_while_gate_pending(self):
        """Regular card move refused with gate_pending while plan_review gate not approved."""
        task = self.svc.create_card(self.did, "task", "Impl", assignee="developer-agent",
                                    complexity="low", impact="low", risk="low",
                                    justification="changes foo.py")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(task, "dev", actor="developer-agent")
        self.assertEqual(cm.exception.code, "gate_pending")

    def test_advance_phase_refused_while_gate_pending(self):
        """advance_phase from plan_review to execution refused while gate not approved."""
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, actor="architect-agent")
        self.assertEqual(cm.exception.code, "gate_pending")

    def test_nusm_decide_plan_review_opens_gate(self):
        """nusm_decide with gate='plan_review' opens the gate and allows advance_phase."""
        self._approve_plan_review()
        # now advance_phase should succeed
        phase = self.svc.advance_phase(self.did, actor="architect-agent")
        self.assertEqual(phase, "execution")

    def test_evaluation_card_unaffected_by_pending_gate(self):
        """Evaluation cards (scout-agent) can still move planned->done during plan_review."""
        eval_card = self.svc.create_card(
            self.did, "task", "Evaluate X", assignee="scout-agent",
            complexity="low", impact="low", risk="low",
            justification="evaluates approach", is_evaluation=True,
        )
        # should not raise gate_pending
        self.svc.move_card(eval_card, "done", actor="scout-agent")
        col = self.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (eval_card,)).fetchone()[0]
        self.assertEqual(col, "done")

    def test_gate_pending_after_new_trd_version(self):
        """Gate closes if TRD document is updated after the approval."""
        self._approve_plan_review()
        # save a new TRD version — this reopens the gate
        self.svc.save_document(self.did, "trd", "# TRD v2 updated", author="architect-agent")
        # advance_phase should now be refused again (gate_pending)
        # Note: demand is still in plan_review (we didn't advance yet)
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, actor="architect-agent")
        self.assertEqual(cm.exception.code, "gate_pending")

    def test_move_card_allowed_in_execution_after_gate_approved(self):
        """After gate approval and phase advance, cards move normally in execution."""
        self._approve_plan_review()
        self.svc.advance_phase(self.did, actor="architect-agent")  # -> execution
        self.assertEqual(self.phase(), "execution")
        task = self.svc.create_card(self.did, "task", "Impl", assignee="developer-agent",
                                    complexity="low", impact="low", risk="low",
                                    justification="changes foo.py")
        # planned -> dev should work in execution
        self.svc.move_card(task, "dev", actor="developer-agent")
        col = self.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (task,)).fetchone()[0]
        self.assertEqual(col, "dev")


class LateGateAndTrdStepTest(ServiceBase):
    """Item 6: a gate passed without approval can be decided later.  Item 9: the TRD cannot fall behind."""

    def setUp(self):
        super().setUp()
        self.to_standard_execution()

    def _operator_ok(self, text="aprovado"):
        return self.svc.record_operator_message(text, session_id="s1", demand_id=self.did)

    def test_no_late_gate_when_everything_was_approved(self):
        self.assertEqual(self.svc.late_gates(self.did), [])
        with self.assertRaises(Refused) as cm:
            self.svc.decide(self.did, "prd", "approved", actor="operator", message_id=self._operator_ok())
        self.assertEqual(cm.exception.code, "wrong_phase")

    def test_new_trd_version_in_execution_can_be_approved_late(self):
        self.svc.save_document(self.did, "trd", "# TRD v2", author="architect-agent")
        self.assertEqual(self.svc.late_gates(self.did), ["trd", "plan_review"])
        self.svc.decide(self.did, "trd", "approved", actor="operator", message_id=self._operator_ok())
        self.svc.decide(self.did, "plan_review", "approved", actor="operator", message_id=self._operator_ok("ok"))
        self.assertEqual(self.svc.late_gates(self.did), [])
        self.assertEqual(self.phase(), "execution")  # a late decision never moves the demand

    def test_late_decision_still_needs_an_operator_approval_message(self):
        self.svc.save_document(self.did, "trd", "# TRD v2", author="architect-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.decide(self.did, "trd", "approved", actor="operator",
                            message_id=self._operator_ok("corrija tudo"))
        self.assertEqual(cm.exception.code, "not_an_approval")

    def test_architect_validation_needs_a_trd_line(self):
        for text in ("matches", "trd: maybe"):
            with self.subTest(text=text), self.assertRaises(Refused) as cm:
                self.svc.add_evidence(self.did, "architect_validation", text, author="architect-agent")
            self.assertEqual(cm.exception.code, "trd_line_missing")
        with self.assertRaises(Refused) as cm:
            self.svc.add_evidence(self.did, "architect_validation", "trd: v9", author="architect-agent")
        self.assertEqual(cm.exception.code, "trd_version_mismatch")
        self.assertTrue(self.svc.add_evidence(self.did, "architect_validation", "ok\ntrd: unchanged",
                                              author="architect-agent"))
        self.svc.save_document(self.did, "trd", "# TRD v2", author="architect-agent")
        self.assertTrue(self.svc.add_evidence(self.did, "architect_validation", "TRD: v2", author="architect-agent"))

    def test_cycle_cannot_close_with_an_unapproved_trd(self):
        task = self.svc.create_card(self.did, "task", "Impl", assignee="developer-agent", complexity="low",
                                    impact="low", risk="low", justification="changes foo.py")
        self.store.conn.execute("UPDATE cards SET column_name='done' WHERE id=?", (task,))
        self.store.conn.commit()
        self.svc.save_document(self.did, "trd", "# TRD v2", author="architect-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, actor="manager-agent")
        self.assertEqual(cm.exception.code, "trd_stale")
        self.svc.decide(self.did, "trd", "approved", actor="operator", message_id=self._operator_ok())
        self.assertEqual(self.svc.advance_phase(self.did, actor="manager-agent"), "validation")


class RoleChecksTest(ServiceBase):
    """FINDING-QA-DONE-PRE: criteria and phase advances only by the roles that own them."""

    def test_add_criterion_needs_an_author_role(self):
        for actor in (None, "developer-agent", "security-agent", "scout-agent", "data-agent"):
            with self.subTest(actor=actor), self.assertRaises(Refused) as cm:
                self.svc.add_criterion(self.did, "prd", "x", actor=actor)
            self.assertEqual(cm.exception.code, "wrong_role")
        self.assertTrue(self.svc.add_criterion(self.did, "prd", "x", actor="qa-agent"))

    def test_advance_phase_needs_an_owner_role(self):
        self.svc.set_track(self.did, "standard", actor="product-agent", reason="full", risk_flags=set())
        self.svc.save_document(self.did, "prd", "# PRD", author="product-agent")
        for actor in ("developer-agent", "qa-agent", "security-agent", "scout-agent", "data-agent", "x"):
            with self.subTest(actor=actor), self.assertRaises(Refused) as cm:
                self.svc.advance_phase(self.did, actor=actor)
            self.assertEqual(cm.exception.code, "wrong_role")
        self.assertEqual(self.svc.advance_phase(self.did, actor="product-agent"), "prd_review")


class ProxyTest(ServiceBase):
    proxy = True

    def test_proxy_mode_flags_by_proxy(self):
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# v1", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        self.svc.decide(self.did, "summary", "approved", actor="assistant-proxy", reason="operator delegated")
        row = self.store.conn.execute("SELECT by_proxy, actor FROM decisions").fetchone()
        self.assertEqual(tuple(row), (1, "assistant-proxy"))

    def test_proxy_refused_without_mode(self):
        self.svc.proxy_mode = False
        self.svc.set_track(self.did, "lean", actor="product-agent", reason="small", risk_flags=set())
        self.svc.save_document(self.did, "summary", "# v1", author="product-agent")
        self.svc.advance_phase(self.did, actor="product-agent")
        with self.assertRaises(Refused):
            self.svc.decide(self.did, "summary", "approved", actor="assistant-proxy")


class CardTest(ServiceBase):
    def setUp(self):
        super().setUp()
        self.to_lean_execution()
        self.epic = self.svc.create_card(self.did, "epic", "Auth")
        self.task = self.svc.create_card(self.did, "task", "Login endpoint", parent_id=self.epic,
                                         assignee="developer-agent", complexity="medium", impact="medium",
                                         risk="high", risk_dimension="security", justification="auth path")
        self.crit = self.svc.add_criterion(self.did, "prd", "Wrong password returns 401", card_id=self.task, actor="planner-agent")

    def col(self, card=None):
        return self.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (card or self.task,)).fetchone()[0]

    def test_subtask_has_no_score(self):
        with self.assertRaises(Refused) as cm:
            self.svc.create_card(self.did, "subtask", "x", parent_id=self.task, complexity="low")
        self.assertEqual(cm.exception.code, "subtask_no_score")

    def test_card_cannot_skip_security(self):
        self.svc.move_card(self.task, "dev", actor="developer-agent")
        self.svc.add_evidence(self.did, "commit", "diff", card_id=self.task, commit_sha="abc1234", author="developer-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.task, "qa", actor="developer-agent")
        self.assertEqual(cm.exception.code, "illegal_move")

    def test_dev_to_security_needs_commit(self):
        self.svc.move_card(self.task, "dev", actor="developer-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.task, "security", actor="developer-agent")
        self.assertEqual(cm.exception.code, "missing_evidence")

    def full_path_to_qa(self):
        self.svc.move_card(self.task, "dev", actor="developer-agent")
        self.svc.add_evidence(self.did, "commit", "diff", card_id=self.task, commit_sha="abc1234", author="developer-agent")
        self.svc.move_card(self.task, "security", actor="developer-agent")
        self.svc.add_evidence(self.did, "security_scan", "no findings", card_id=self.task, author="security-agent")
        self.svc.move_card(self.task, "qa", actor="security-agent")

    def test_blocking_finding_holds_security(self):
        self.svc.move_card(self.task, "dev", actor="developer-agent")
        self.svc.add_evidence(self.did, "commit", "diff", card_id=self.task, commit_sha="abc1234", author="developer-agent")
        self.svc.move_card(self.task, "security", actor="developer-agent")
        self.svc.add_evidence(self.did, "security_scan", "1 finding", card_id=self.task, author="security-agent")
        self.svc.add_evidence(self.did, "finding_blocking", "password logged", card_id=self.task, author="security-agent")
        with self.assertRaises(Refused):
            self.svc.move_card(self.task, "qa", actor="security-agent")
        self.svc.move_card(self.task, "dev", actor="security-agent", reason="password logged")
        self.assertEqual(self.col(), "dev")

    def test_qa_requires_verified_criteria(self):
        self.full_path_to_qa()
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.task, "validation", actor="qa-agent")
        self.assertEqual(cm.exception.code, "criteria_open")
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=self.task, author="qa-agent")
        self.svc.set_criterion(self.crit, "verified", ev, actor="qa-agent")
        self.svc.move_card(self.task, "validation", actor="qa-agent")
        self.assertEqual(self.col(), "validation")

    def test_bug_returns_to_dev(self):
        self.full_path_to_qa()
        self.svc.move_card(self.task, "dev", actor="qa-agent", reason="bug: 500 on wrong password")
        self.assertEqual(self.col(), "dev")
        with self.assertRaises(Refused):
            self.svc.move_card(self.task, "planned", actor="qa-agent")

    def test_done_requires_validations(self):
        self.full_path_to_qa()
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=self.task, author="qa-agent")
        self.svc.set_criterion(self.crit, "verified", ev, actor="qa-agent")
        self.svc.move_card(self.task, "validation", actor="qa-agent")
        with self.assertRaises(Refused):
            self.svc.move_card(self.task, "done", actor="architect-agent")
        self.svc.add_evidence(self.did, "architect_validation", "matches TRD\ntrd: unchanged", card_id=self.task, author="architect-agent")
        self.svc.add_evidence(self.did, "product_validation", "matches PRD", card_id=self.task, author="product-agent")
        self.svc.move_card(self.task, "done", actor="product-agent")
        self.assertEqual(self.col(), "done")

    def test_lean_demand_reaches_ready_for_merge(self):
        with self.assertRaises(Refused) as cm:
            self.svc.advance_phase(self.did, actor="manager-agent")
        self.assertEqual(cm.exception.code, "tasks_open")
        self.test_done_requires_validations()
        self.svc.advance_phase(self.did, actor="manager-agent")
        row = self.store.conn.execute("SELECT phase, status FROM demands WHERE id=?", (self.did,)).fetchone()
        self.assertEqual(tuple(row), ("ready_for_merge", "ready_for_merge"))

    def test_evidence_truncation_flags(self):
        os.environ["NUSM_EVIDENCE_MAX"] = "200"
        big = os.urandom(50_000)  # incompressible
        eid = self.svc.add_evidence(self.did, "log", big, card_id=self.task)
        row = self.store.conn.execute("SELECT truncated, size FROM evidence WHERE id=?", (eid,)).fetchone()
        self.assertEqual(tuple(row), (1, 50_000))
        small = self.svc.add_evidence(self.did, "log", "ok", card_id=self.task)
        self.assertEqual(self.svc.read_evidence(small), b"ok")


class CriterionEvidenceKindTest(ServiceBase):
    def setUp(self):
        super().setUp()
        self.to_lean_execution()
        self.epic = self.svc.create_card(self.did, "epic", "Auth")
        self.task = self.svc.create_card(self.did, "task", "Login endpoint", parent_id=self.epic,
                                         assignee="developer-agent", complexity="medium", impact="medium",
                                         risk="high", risk_dimension="security", justification="auth path")
        self.prd_crit = self.svc.add_criterion(self.did, "prd", "Wrong password returns 401", card_id=self.task, actor="planner-agent")
        self.trd_crit = self.svc.add_criterion(self.did, "trd", "Login uses POST /login", card_id=self.task, actor="planner-agent")

    def test_trd_verified_with_commit_is_refused_evidence_kind_required(self):
        ev = self.svc.add_evidence(self.did, "commit", "diff", card_id=self.task, commit_sha="abc1234",
                                   author="developer-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.set_criterion(self.trd_crit, "verified", ev, actor="qa-agent")
        self.assertEqual(cm.exception.code, "evidence_kind_required")

    def test_trd_verified_with_test_result_is_accepted(self):
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=self.task, author="qa-agent")
        self.svc.set_criterion(self.trd_crit, "verified", ev, actor="qa-agent")
        row = self.store.conn.execute("SELECT status, evidence_id FROM criteria WHERE id=?",
                                      (self.trd_crit,)).fetchone()
        self.assertEqual(tuple(row), ("verified", ev))

    def test_prd_verified_with_product_validation_is_accepted(self):
        ev = self.svc.add_evidence(self.did, "product_validation", "matches PRD", card_id=self.task,
                                   author="product-agent")
        self.svc.set_criterion(self.prd_crit, "verified", ev, actor="qa-agent")
        row = self.store.conn.execute("SELECT status, evidence_id FROM criteria WHERE id=?",
                                      (self.prd_crit,)).fetchone()
        self.assertEqual(tuple(row), ("verified", ev))

    def test_prd_verified_with_commit_is_refused_evidence_kind_required(self):
        ev = self.svc.add_evidence(self.did, "commit", "diff", card_id=self.task, commit_sha="abc1234",
                                   author="developer-agent")
        with self.assertRaises(Refused) as cm:
            self.svc.set_criterion(self.prd_crit, "verified", ev, actor="qa-agent")
        self.assertEqual(cm.exception.code, "evidence_kind_required")


class EpicAutoCloseTest(ServiceBase):
    def setUp(self):
        super().setUp()
        self.to_lean_execution()
        self.epic = self.svc.create_card(self.did, "epic", "Auth")

    def col(self, card):
        return self.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (card,)).fetchone()[0]

    def epic_transitions(self):
        return [tuple(r) for r in self.store.conn.execute(
            "SELECT from_state, to_state, actor FROM transitions WHERE card_id=? ORDER BY id", (self.epic,))]

    def make_task(self, title, parent: "str | None" = "__epic__"):
        parent_id = self.epic if parent == "__epic__" else parent
        return self.svc.create_card(self.did, "task", title, parent_id=parent_id, assignee="developer-agent",
                                    complexity="low", impact="low", risk="low", justification="changes auth.py")

    def drive_to_validation(self, card):
        crit = self.svc.add_criterion(self.did, "prd", f"works: {card}", card_id=card, actor="planner-agent")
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

    def drive_to_done(self, card):
        self.drive_to_validation(card)
        self.svc.move_card(card, "done", actor="product-agent")

    def test_epic_stays_planned_after_first_task_and_closes_after_second(self):
        t1 = self.make_task("Task 1")
        t2 = self.make_task("Task 2")
        self.drive_to_done(t1)
        self.assertEqual(self.col(t1), "done")
        self.assertEqual(self.col(self.epic), "planned")
        self.assertEqual(self.epic_transitions(), [])
        self.drive_to_done(t2)
        self.assertEqual(self.col(t2), "done")
        self.assertEqual(self.col(self.epic), "done")

    def test_epic_closes_with_manager_agent_transition(self):
        t1 = self.make_task("Task 1")
        t2 = self.make_task("Task 2")
        self.drive_to_done(t1)
        self.drive_to_done(t2)
        self.assertEqual(self.epic_transitions(), [("planned", "done", "manager-agent")])

    def test_task_without_parent_does_not_break_or_close_epic(self):
        task = self.make_task("Orphan", parent=None)
        self.drive_to_done(task)
        self.assertEqual(self.col(task), "done")
        self.assertEqual(self.col(self.epic), "planned")
        self.assertEqual(self.epic_transitions(), [])

    def test_epic_without_child_tasks_stays_planned(self):
        sub = self.svc.create_card(self.did, "subtask", "loose subtask", parent_id=self.epic)
        self.drive_to_done(sub)
        self.assertEqual(self.col(sub), "done")
        self.assertEqual(self.col(self.epic), "planned")
        self.assertEqual(self.epic_transitions(), [])

    def test_manual_epic_move_still_refused(self):
        t1 = self.make_task("Task 1")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.epic, "done", actor="manager-agent")
        self.assertEqual(cm.exception.code, "epic_not_movable")
        self.assertEqual(self.col(self.epic), "planned")
        self.drive_to_done(t1)
        self.assertEqual(self.col(self.epic), "done")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.epic, "dev", actor="manager-agent")
        self.assertEqual(cm.exception.code, "epic_not_movable")

    def test_epic_close_is_one_replay_safe_journal_commit(self):
        orphan = self.make_task("Orphan", parent=None)
        task = self.make_task("Task 2")
        self.drive_to_validation(orphan)
        self.drive_to_validation(task)
        captured = []
        real_record = journal.record

        def spy(kind, ops, **kw):
            p = real_record(kind, ops, **kw)
            captured.append((kind, ops, json.loads(p.read_text(encoding="utf-8"))))
            return p

        with mock.patch.object(journal, "record", side_effect=spy):
            self.svc.move_card(task, "done", actor="product-agent")
        self.assertEqual(len(captured), 1)
        kind, ops, entry = captured[0]
        self.assertEqual(kind, "transition")
        updated = [op["where"]["id"] for op in ops if op["op"] == "update" and op["table"] == "cards"]
        self.assertEqual(updated, [task, self.epic])
        inserted = [op["row"]["card_id"] for op in ops if op["op"] == "insert" and op["table"] == "transitions"]
        self.assertEqual(inserted, [task, self.epic])
        epic_row = next(op["row"] for op in ops if op["op"] == "insert" and op["table"] == "transitions"
                        and op["row"]["card_id"] == self.epic)
        self.assertEqual((epic_row["from_state"], epic_row["to_state"], epic_row["actor"]),
                         ("planned", "done", "manager-agent"))
        # Replaying the very same journal entry (same key) is a no-op: no duplicate transition.
        res = apply(self.store, entry)
        self.assertTrue(res.get("skipped"))
        self.assertEqual(self.epic_transitions(), [("planned", "done", "manager-agent")])
        self.assertEqual(self.col(self.epic), "done")


class ProxyModeDecisionTimeRegressionTest(ServiceBase):
    """Regression: proxy_mode must be re-read at decide(), not captured at Service init."""

    def test_proxy_mode_read_at_decision_time(self):
        proxy_state = [False]
        svc = Service(self.store, flow.load(), proxy_mode=lambda: proxy_state[0])

        def _decide(session_id, demand_id):
            svc.set_track(demand_id, "lean", actor="product-agent", reason="small", risk_flags=set())
            svc.save_document(demand_id, "summary", "# v1", author="product-agent")
            svc.advance_phase(demand_id, actor="product-agent")
            mid = svc.record_operator_message("I approve", session_id=session_id, demand_id=demand_id)
            svc.decide(demand_id, "summary", "approved", actor="operator", message_id=mid)
            return self.store.conn.execute(
                "SELECT by_proxy FROM decisions WHERE demand_id=?", (demand_id,)
            ).fetchone()[0]

        # Decision 1: proxy_state=False → by_proxy must be 0
        did1 = svc.open_demand(self.pid, "Demand A", author="operator")
        self.assertEqual(_decide("s1", did1), 0)

        # Switch proxy_mode on without recreating the service
        proxy_state[0] = True

        # Decision 2: proxy_state=True → by_proxy must be 1
        did2 = svc.open_demand(self.pid, "Demand B", author="operator")
        self.assertEqual(_decide("s2", did2), 1)


class DeleteTest(ServiceBase):
    def test_delete_requires_manager_and_operator_order(self):
        order = self.svc.record_operator_message("delete demand data", session_id="s1", demand_id=self.did)
        agent_msg = self.svc.post(self.did, "qa-agent", "please delete")
        with self.assertRaises(Refused) as cm:
            self.svc.delete({"demand_id": self.did}, actor="qa-agent", order_message_id=order)
        self.assertEqual(cm.exception.code, "not_manager")
        with self.assertRaises(Refused) as cm:
            self.svc.delete({"demand_id": self.did}, actor="manager-agent", order_message_id=agent_msg)
        self.assertEqual(cm.exception.code, "no_operator_order")
        n = self.svc.delete({"demand_id": self.did}, actor="manager-agent", order_message_id=order)
        self.assertGreater(n, 0)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM demands").fetchone()[0], 0)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM deletions").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
