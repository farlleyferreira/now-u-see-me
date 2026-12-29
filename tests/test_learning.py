"""AD-15: learning opportunities per cycle (AC-19)."""
import json
import zlib

from nowuseeme import context, docs_export, mcp_server, paths, profiles, report
from nowuseeme.flow import load as load_flow
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store
from tests.support import TempHome

VALID = {
    "went_well": ["Testes rodaram antes do commit", "Gate do plano barrou card cedo"],
    "went_badly": ["Dois retornos de segurança por permissão de arquivo"],
    "recommendations": ["Rodar checklist de permissões antes de abrir o PR", "Dividir cards de schema"],
}


class LearningBase(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, load_flow(), proxy_mode=True)
        self.pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(self.pid, "Ciclo de aprendizados", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def add(self, content, author="manager-agent"):
        return self.svc.add_evidence(self.did, "learning_opportunities", content, author=author)


class LearningEvidenceTest(LearningBase):
    def test_manager_records_learning_and_report_computes_it(self):
        eid = self.add(json.dumps(VALID, ensure_ascii=False))
        self.assertTrue(eid.startswith("evd_"))
        data = report.compute(self.store, self.did)
        self.assertEqual(data["learning"], VALID)

    def test_only_manager_agent_records_learning_opportunities(self):
        for author in ("developer-agent", "product-agent", "qa-agent", "architect-agent", "operator", None):
            with self.subTest(author=author):
                with self.assertRaises(Refused) as ctx:
                    self.add(json.dumps(VALID), author=author)
                self.assertEqual(ctx.exception.code, "wrong_role")

    def test_invalid_content_is_refused_and_not_stored(self):
        bad = [
            "not json",
            "[]",
            json.dumps({"went_well": []}),  # missing keys
            json.dumps({"went_well": "x", "went_badly": [], "recommendations": []}),
            json.dumps({"went_well": [1], "went_badly": [], "recommendations": []}),
            json.dumps({"went_well": ["  "], "went_badly": [], "recommendations": []}),
        ]
        for content in bad:
            with self.subTest(content=content):
                with self.assertRaises(Refused) as ctx:
                    self.add(content)
                self.assertEqual(ctx.exception.code, "invalid")
        n = self.store.conn.execute("SELECT count(*) FROM evidence WHERE demand_id=?", (self.did,)).fetchone()[0]
        self.assertEqual(n, 0)

    def test_empty_lists_are_accepted(self):
        empty = {"went_well": [], "went_badly": [], "recommendations": []}
        self.add(json.dumps(empty))
        self.assertEqual(report.compute(self.store, self.did)["learning"], empty)

    def test_latest_learning_evidence_wins(self):
        first = dict(VALID, went_well=["primeiro"])
        second = dict(VALID, went_well=["segundo"])
        self.add(json.dumps(first, ensure_ascii=False))
        self.add(json.dumps(second, ensure_ascii=False))
        self.assertEqual(report.compute(self.store, self.did)["learning"]["went_well"], ["segundo"])

    def test_corrupt_stored_evidence_is_ignored(self):
        self.store.conn.execute(
            "INSERT INTO evidence(id, demand_id, kind, data, size, sha256, created_at) VALUES(?,?,?,?,?,?,?)",
            ("evd_corrupt", self.did, "learning_opportunities", zlib.compress(b"{bad"), 4, "x", 1.0))
        self.assertIsNone(report.compute(self.store, self.did)["learning"])


class LearningReportTest(LearningBase):
    def test_markdown_has_section_and_items(self):
        self.add(json.dumps(VALID, ensure_ascii=False))
        md = report.render_markdown(report.compute(self.store, self.did))
        self.assertIn("## Learning opportunities", md)
        for en, items in (("What went well", VALID["went_well"]), ("What went poorly", VALID["went_badly"]),
                          ("What to change in the next demand", VALID["recommendations"])):
            self.assertIn(f"### {en}", md)
            for item in items:
                self.assertIn(f"- {item}", md)

    def test_markdown_uses_dash_without_data(self):
        md = report.render_markdown(report.compute(self.store, self.did))
        block = md.split("## Learning opportunities", 1)[1].split("## Methodology", 1)[0]
        self.assertEqual(block.count("- —"), 3)

    def test_html_has_pt_br_section_and_items(self):
        self.add(json.dumps(VALID, ensure_ascii=False))
        html = report.render_html(report.compute(self.store, self.did))
        self.assertIn("Oportunidades de aprendizado", html)
        for label in ("O que foi bem", "O que foi mal", "O que mudar na próxima demanda"):
            self.assertIn(label, html)
        for item in VALID["went_well"] + VALID["went_badly"] + VALID["recommendations"]:
            self.assertIn(item, html)
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_html_without_learning_shows_dash(self):
        html = report.render_html(report.compute(self.store, self.did))
        section = html.split("Oportunidades de aprendizado", 1)[1].split("</section>", 1)[0]
        self.assertEqual(section.count("<li>—</li>"), 3)

    def test_html_escapes_learning_content(self):
        payload = {
            "went_well": ['<script>alert("x")</script>'],
            "went_badly": ["<img src=x onerror=1>"],
            "recommendations": ["a & b"],
        }
        self.add(json.dumps(payload))
        html = report.render_html(report.compute(self.store, self.did))
        self.assertNotIn('<script>alert("x")</script>', html)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("a &amp; b", html)


class LearningWorkflowTest(LearningBase):
    def _lean_to_ready(self):
        self.svc.set_track(self.did, "lean", "product-agent", "text only", set())
        self.svc.save_document(self.did, "summary", "# Resumo", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "# Resumo", "product-agent")
        mid = self.svc.record_operator_message("aprovado", "s1", self.did)
        self.svc.decide(self.did, "summary", "approved", "operator", mid)
        self.svc.advance_phase(self.did, "product-agent")
        card = self.svc.create_card(self.did, "task", "Tarefa", complexity="low", impact="low", risk="low",
                                    justification="texto apenas", assignee="developer-agent")
        crit = self.svc.add_criterion(self.did, "prd", "funciona", card_id=card, actor="planner-agent")
        self.svc.move_card(card, "dev", "developer-agent")
        self.svc.add_evidence(self.did, "commit", "diff", card_id=card, commit_sha="abc1234", author="developer-agent")
        self.svc.move_card(card, "security", "developer-agent")
        self.svc.add_evidence(self.did, "security_scan", "ok", card_id=card, author="security-agent")
        self.svc.move_card(card, "qa", "security-agent")
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=card, author="qa-agent")
        self.svc.set_criterion(crit, "verified", ev, "qa-agent")
        self.svc.move_card(card, "validation", "qa-agent")
        self.svc.add_evidence(self.did, "product_validation", "ok", card_id=card, author="product-agent")
        self.svc.move_card(card, "done", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")  # execution -> ready_for_merge

    def test_cycle_close_records_learning_through_mcp_and_exports_html(self):
        self._lean_to_ready()
        res = mcp_server.call(self.svc, "nusm_add_evidence", {
            "demand_id": self.did, "kind": "learning_opportunities", "author": "manager-agent",
            "content": json.dumps(VALID, ensure_ascii=False)})
        self.assertTrue(res["evidence_id"].startswith("evd_"))
        out = mcp_server.call(self.svc, "nusm_report", {"demand_id": self.did})
        self.assertIn("## Learning opportunities", out["markdown"])
        self.assertIn(VALID["recommendations"][0], out["markdown"])
        files = docs_export.export(self.store, self.did, self.home)
        report_html = [f for f in files if f.name == "report.html"][0]
        content = report_html.read_text(encoding="utf-8")
        self.assertIn("Oportunidades de aprendizado", content)
        self.assertIn(VALID["recommendations"][0], content)

    def test_mcp_data_and_content_aliases_are_equivalent_and_data_still_required(self):
        res = mcp_server.call(self.svc, "nusm_add_evidence", {
            "demand_id": self.did, "kind": "learning_opportunities", "author": "manager-agent",
            "data": json.dumps(VALID, ensure_ascii=False)})
        self.assertTrue(res["evidence_id"].startswith("evd_"))
        with self.assertRaises(KeyError):
            mcp_server.call(self.svc, "nusm_add_evidence", {
                "demand_id": self.did, "kind": "log", "author": "manager-agent"})

    def test_mcp_reports_refusal_for_wrong_role_and_bad_content(self):
        bad_role = mcp_server.handle(self.svc, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "nusm_add_evidence", "arguments": {
                    "demand_id": self.did, "kind": "learning_opportunities", "author": "developer-agent",
                    "content": json.dumps(VALID)}}})
        self.assertIn("REFUSED(wrong_role)", bad_role["content"][0]["text"])
        bad_content = mcp_server.handle(self.svc, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": "nusm_add_evidence", "arguments": {
                    "demand_id": self.did, "kind": "learning_opportunities", "author": "manager-agent",
                    "content": "{}"}}})
        self.assertIn("REFUSED(invalid)", bad_content["content"][0]["text"])

    def test_mcp_schema_advertises_content_alias_and_learning_kind(self):
        tool = mcp_server.TOOLS["nusm_add_evidence"]
        self.assertIn("content", tool[1]["properties"])
        self.assertIn("data", tool[1]["properties"])
        self.assertIn("learning_opportunities", tool[0])

    def test_manager_soul_skill_and_context_guide_learning_step(self):
        self.assertIn("learning_opportunities", profiles.render("manager-agent"))
        from importlib import resources
        skill_text = resources.files("nowuseeme").joinpath("skills/manager/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("learning_opportunities", skill_text)
        self.assertIn("learning_opportunities", context.next_step("standard", "ready_for_merge"))
        self.assertIn("Oportunidades de aprendizado", profiles.render("manager-agent"))
