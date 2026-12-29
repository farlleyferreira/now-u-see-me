import contextlib
import io
import unittest
from html.parser import HTMLParser

from nowuseeme import cli, flow, paths, report
from nowuseeme.app import open_service
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class ReportTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load(), proxy_mode=True)
        self.pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(self.pid, "Login", "operator")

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
        crit = self.svc.add_criterion(self.did, "prd", "c", card_id=t, actor="planner-agent")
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
        self.svc.save_document(self.did, "summary", "s", "product-agent")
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

    def test_render_html_is_complete_pt_br_page(self):
        html = report.render_html(report.compute(self.store, self.did))
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('<html lang="pt-BR">', html)
        self.assertIn('<meta charset="utf-8">', html)
        self.assertIn('name="viewport"', html)
        self.assertIn("<title>", html)
        self.assertIn("Login", html)
        for label in ("Fluxo", "Afirmações verificadas", "Tokens", "Metodologia e limitações",
                      "Tempo de espera humana nos portões", "Ciclos dev ↔ QA", "Retornos de segurança",
                      "Rendimento de primeira passagem em QA", "Falhas operacionais", "Falhas de qualidade",
                      "Decisões em nome do operador", "Título", "Trilha", "Status"):
            self.assertIn(label, html)
        for english in ("Flow</h2>", "Verified claims", "Methodology &amp; limitations",
                        "Human wait", "First-pass yield", "Decisions taken by proxy"):
            self.assertNotIn(english, html)
        # Missing data renders as an em dash, never as a fabricated zero.
        self.assertIn("—", html)
        self.assertIn("<td>—</td>", html)
        self.assertNotIn("0.00", html)
        # No external resources and no JavaScript.
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("<link", html.lower())
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        HTMLParser().feed(html)  # parses without error

    def test_render_html_uses_hermes_theme_vars_with_fallbacks(self):
        html = report.render_html(report.compute(self.store, self.did))
        for var in ("--foreground", "--muted-foreground", "--accent", "--border", "--card"):
            self.assertIn(f"var({var},", html)
        self.assertIn("@media", html)  # responsive

    def test_render_html_translates_labels_and_formats_numbers(self):
        data = report.compute(self.store, self.did)
        data["demand"].update({"track": "lean", "status": "ready_for_merge"})
        data["phase_durations_s"] = {"interview": 12.0, "prd_review": 3.0}
        data["human_wait_s"] = 2.5
        data["dev_qa_loops"] = 1
        data["security_returns"] = 0
        data["fpy"] = 0.5
        data["operational_failures"] = 0
        data["quality_failures"] = 1
        data["by_proxy_decisions"] = 1
        data["claims"] = {"developer-agent": {"verified": 2, "contradicted": 1, "unverifiable": 0,
                                              "no_evidence": 0, "unchecked": 1}}
        data["tokens"] = {"developer-agent": {"calls": 1, "input": 10, "output": 5,
                                              "cache_read": 0, "cache_write": 0}}
        html = report.render_html(data)
        for label in ("Entrevista", "Aprovação do PRD", "enxuta", "Pronta para merge", "0.50", "2.50",
                      "verificadas", "contraditórias", "não verificáveis", "sem evidência", "não checadas",
                      "chamadas", "entrada", "saída", "leitura de cache", "escrita de cache"):
            self.assertIn(label, html)
        self.assertNotIn("interview", html)
        self.assertNotIn("ready_for_merge", html)

    def test_render_html_escapes_dynamic_strings(self):
        did = self.svc.open_demand(self.pid, '<script>alert("x")</script> & <b>t</b>', "operator")
        data = report.compute(self.store, did)
        data["demand"]["track"] = '<img src=x onerror="1">'
        data["demand"]["status"] = "open"
        data["claims"] = {'<img src=x onerror=1>': {"verified": 1, "contradicted": 0, "unverifiable": 0,
                                                     "no_evidence": 0, "unchecked": 0}}
        data["tokens"] = {'q"<b>': {"calls": 1, "input": 1, "output": 0, "cache_read": 0, "cache_write": 0}}
        html = report.render_html(data)
        self.assertNotIn('<script>alert("x")</script>', html)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; &lt;b&gt;t&lt;/b&gt;", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;img src=x onerror=1&gt;", html)
        self.assertIn("&lt;img src=x onerror=&quot;1&quot;&gt;", html)
        self.assertIn("q&quot;&lt;b&gt;", html)

    def test_cli_report_html_flag_prints_html(self):
        store = open_service().store
        svc = Service(store, flow.load())
        pid = svc.register_project("cli", str(self.home))
        did = svc.open_demand(pid, "Relatório HTML", "operator")
        store.close()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["report", did, "--html"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertTrue(text.startswith("<!doctype html>"))
        self.assertIn('<html lang="pt-BR">', text)
        self.assertIn("Relatório HTML", text)
        self.assertIn("Fluxo", text)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["report", did, "--json"]), 0)
            md_out = io.StringIO()
            with contextlib.redirect_stdout(md_out):
                self.assertEqual(cli.main(["report", did]), 0)
        self.assertIn("# Cycle report", md_out.getvalue())

    def test_cli_report_html_and_json_are_mutually_exclusive(self):
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["report", self.did, "--html", "--json"]), 2)


if __name__ == "__main__":
    unittest.main()
