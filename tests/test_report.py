import unittest

from nowuseeme import flow, paths, report
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class ReportTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load(), proxy_mode=True)
        pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(pid, "Login", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_missing_data_renders_dash(self):
        data = report.compute(self.store, self.did)
        self.assertIsNone(data["fpy"])
        self.assertIsNone(data["tokens"])
        md = report.render_markdown(data)
        self.assertIn("First-pass yield in QA: —", md)
        self.assertIn("Methodology & limitations", md)

    def _task_through(self, title, bounce):
        t = self.svc.create_card(self.did, "task", title, complexity="low", impact="low", risk="low",
                                 justification="changes test files")
        crit = self.svc.add_criterion(self.did, "prd", "c", card_id=t)
        self.svc.move_card(t, "dev", "developer-agent")
        self.svc.add_evidence(self.did, "commit", "d", card_id=t, commit_sha="a", author="developer-agent")
        self.svc.move_card(t, "security", "developer-agent")
        self.svc.add_evidence(self.did, "security_scan", "ok", card_id=t, author="security-agent")
        self.svc.move_card(t, "qa", "security-agent")
        if bounce:
            self.svc.move_card(t, "dev", "qa-agent", "bug")
            self.svc.add_evidence(self.did, "commit", "fix", card_id=t, commit_sha="b", author="developer-agent")
            self.svc.move_card(t, "security", "developer-agent")
            self.svc.add_evidence(self.did, "security_scan", "ok", card_id=t, author="security-agent")
            self.svc.move_card(t, "qa", "security-agent")
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=t, author="qa-agent")
        self.svc.set_criterion(crit, "verified", ev, "qa-agent")
        self.svc.move_card(t, "validation", "qa-agent")

    def test_fpy_pooled_and_proxy_count(self):
        self.svc.set_track(self.did, "lean", "product-agent", "small", set())
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "s", "product-agent")
        self.svc.decide(self.did, "summary", "approved", "assistant-proxy")
        self.svc.advance_phase(self.did, "product-agent")
        self._task_through("a", bounce=False)
        self._task_through("b", bounce=True)
        self.svc.record_run("developer-agent", demand_id=self.did, input_tokens=10, output_tokens=5)
        data = report.compute(self.store, self.did)
        self.assertEqual(data["fpy"], 0.5)
        self.assertEqual(data["dev_qa_loops"], 1)
        self.assertEqual(data["by_proxy_decisions"], 1)
        self.assertIsNone(data["human_wait_s"])  # proxy decisions are not operator wait
        self.assertEqual(data["tokens"]["developer-agent"]["calls"], 1)
        md = report.render_markdown(data)
        self.assertIn("Decisions taken by proxy (not by the operator): 1", md)
        self.assertIn("First-pass yield in QA: 0.50", md)


if __name__ == "__main__":
    unittest.main()
