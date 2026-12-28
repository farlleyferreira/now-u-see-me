import unittest
import xml.etree.ElementTree as ET  # stdlib ET used on self-generated locale drawio XML in tests only

from nowuseeme import docs_export, flow, paths
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class ExportTest(TempHome):
    def setUp(self):
        super().setUp()
        self.root = self.home / "Área de Trabalho" / "my proj"
        self.root.mkdir(parents=True)
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("demo", str(self.root))
        self.did = self.svc.open_demand(pid, "t", "operator")
        self.svc.save_document(self.did, "prd", "# PRD\nGoal: login\n", "product-agent")
        self.svc.save_document(self.did, "prd_agent", "agent mirror", "product-agent")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_export_paths_with_spaces_and_accents(self):
        files = docs_export.export(self.store, self.did, self.root)
        self.assertEqual([f.name for f in files], ["prd.md", "prd.html", "report.html"])  # agent mirrors are not exported
        text = files[0].read_text(encoding="utf-8")
        self.assertTrue(text.startswith("<!-- nowuseeme: kind=prd version=1 sha256="))
        self.assertIn("Goal: login", text)
        html = files[2].read_text(encoding="utf-8")
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('<html lang="pt-BR">', html)
        self.assertIn(self.did, html)
        self.assertIn("Metodologia e limitações", html)

    def test_export_creates_prd_html(self):
        files = docs_export.export(self.store, self.did, self.root)
        prd_html = files[1]
        self.assertEqual(prd_html.name, "prd.html")
        html = prd_html.read_text(encoding="utf-8")
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('<html lang="pt-BR">', html)
        self.assertIn("<title>PRD</title>", html)
        self.assertIn("<h1>", html)
        self.assertIn("Goal: login", html)

    def test_export_creates_report_html_without_documents(self):
        did = self.svc.open_demand(
            self.store.conn.execute("SELECT id FROM projects LIMIT 1").fetchone()[0], "Sem docs", "operator")
        files = docs_export.export(self.store, did, self.root)
        self.assertEqual([f.name for f in files], ["report.html"])
        self.assertTrue(files[0].parent.name == did)
        html = files[0].read_text(encoding="utf-8")
        self.assertIn("Sem docs", html)
        self.assertIn("—", html)

    def test_scan_edits_ignores_report_html(self):
        docs_export.export(self.store, self.did, self.root)
        report_path = docs_export.export_dir(self.root, self.did) / "report.html"
        report_path.write_text(report_path.read_text(encoding="utf-8") + "<!-- edit -->", encoding="utf-8")
        self.assertEqual(docs_export.scan_edits(self.store, self.did, self.root, self.svc), [])

    def test_edit_becomes_new_version(self):
        f = docs_export.export(self.store, self.did, self.root)[0]
        f.write_text(f.read_text(encoding="utf-8").replace("login", "login and logout"), encoding="utf-8")
        notes = docs_export.scan_edits(self.store, self.did, self.root, self.svc)
        self.assertEqual(notes, ["prd.md: saved as version 2"])
        row = self.store.conn.execute("SELECT author, content FROM documents WHERE kind='prd' AND version=2").fetchone()
        self.assertEqual(row["author"], "file-edit")
        self.assertIn("login and logout", row["content"])
        self.assertEqual(docs_export.scan_edits(self.store, self.did, self.root, self.svc), [])  # header refreshed

    def test_unchanged_export_is_noop(self):
        docs_export.export(self.store, self.did, self.root)
        self.assertEqual(docs_export.scan_edits(self.store, self.did, self.root, self.svc), [])

    def test_stale_edit_reports_conflict(self):
        f = docs_export.export(self.store, self.did, self.root)[0]
        self.svc.save_document(self.did, "prd", "# PRD v2", "product-agent")
        f.write_text(f.read_text(encoding="utf-8") + "\nextra", encoding="utf-8")
        notes = docs_export.scan_edits(self.store, self.did, self.root, self.svc)
        self.assertIn("conflict", notes[0])

    def test_export_creates_drawio_for_atlas_kinds(self):
        self.svc.save_atlas(self.did, "atlas_rules", [
            {"id": "R-1", "text": "Pedido acima de R$ 1.000 exige aprovação", "source": "src/orders.py:42"},
        ], author="scout-agent")
        self.svc.save_atlas(self.did, "atlas_tech", [
            {"name": "api", "kind": "app", "deps": ["db", "fila"], "last_seen_sha": "abc123"},
        ], author="scout-agent")
        files = docs_export.export(self.store, self.did, self.root)
        names = [f.name for f in files]
        for expected in ("atlas_rules.md", "atlas_rules.html", "atlas_rules.drawio",
                         "atlas_tech.md", "atlas_tech.html", "atlas_tech.drawio"):
            self.assertIn(expected, names)
        out = docs_export.export_dir(self.root, self.did)
        rules = ET.fromstring((out / "atlas_rules.drawio").read_text(encoding="utf-8"))
        self.assertEqual(rules.tag, "mxfile")
        self.assertEqual(rules.find("diagram").get("id"), "atlas_rules")
        self.assertEqual(rules.find("diagram/mxGraphModel/root").findall("mxCell")[2].get("vertex"), "1")
        self.assertIn("R-1", (out / "atlas_rules.drawio").read_text(encoding="utf-8"))
        tech = ET.fromstring((out / "atlas_tech.drawio").read_text(encoding="utf-8"))
        self.assertEqual(tech.find("diagram").get("id"), "atlas_tech")
        self.assertIn("api", (out / "atlas_tech.drawio").read_text(encoding="utf-8"))
        self.assertIn("Pedido acima de R$ 1.000 exige aprovação",
                      (out / "atlas_rules.md").read_text(encoding="utf-8"))

    def test_export_reuses_project_atlas_drawio_in_other_demand(self):
        pid = self.store.conn.execute("SELECT id FROM projects LIMIT 1").fetchone()[0]
        self.svc.save_atlas(self.did, "atlas_rules", [
            {"id": "R-1", "text": "Regra do projeto", "source": "src/a.py:1"},
        ], author="scout-agent")
        did2 = self.svc.open_demand(pid, "Sem atlas proprio", "operator")
        files = docs_export.export(self.store, did2, self.root)
        names = [f.name for f in files]
        self.assertIn("atlas_rules.drawio", names)
        drawio = (docs_export.export_dir(self.root, did2) / "atlas_rules.drawio").read_text(encoding="utf-8")
        root = ET.fromstring(drawio)
        self.assertEqual(root.find("diagram").get("id"), "atlas_rules")
        self.assertIn("Regra do projeto", drawio)


class RenderAtlasDrawioTest(unittest.TestCase):
    RULES_MD = ("# Atlas de Regras de Negócio — Demo\n\n## Regras de negócio\n\n"
                "- **R-1** — Pedido acima de R$ 1.000 exige aprovação (`src/orders.py:42`)\n"
                "- **R-2** — Cliente cancelado não pode abrir pedido (`src/customers.py:9`)\n")
    TECH_MD = ("# Atlas de Dependências Técnicas — Demo\n\n## Componentes\n\n"
               "| Componente | Tipo | Dependências | Última revisão (SHA) |\n"
               "|---|---|---|---|\n"
               "| api | app | db, fila | abc123 |\n"
               "| db | database | — | — |\n")

    def _vertices(self, xml_text):
        root = ET.fromstring(xml_text)
        diagram = root.find("diagram")
        model = diagram.find("mxGraphModel")
        cells = model.findall("./root/mxCell")
        return root, diagram, cells, [c for c in cells if c.get("vertex") == "1"]

    def test_rules_mxfile_structure(self):
        xml_text = docs_export.render_atlas_drawio("atlas_rules", self.RULES_MD)
        self.assertTrue(xml_text.startswith('<?xml version="1.0" encoding="UTF-8"?>'))
        root, diagram, cells, vertices = self._vertices(xml_text)
        self.assertEqual(root.tag, "mxfile")
        self.assertEqual(diagram.get("id"), "atlas_rules")
        self.assertEqual(xml_text.count("<diagram "), 1)  # one page per atlas kind
        ids = {c.get("id") for c in cells}
        self.assertTrue({"0", "1"} <= ids)
        self.assertEqual(len(vertices), 2)
        for v in vertices:
            self.assertEqual(v.get("parent"), "1")
            geo = v.find("mxGeometry")
            self.assertIsNotNone(geo)
            self.assertEqual(geo.get("as"), "geometry")
            self.assertGreater(int(geo.get("width")), 0)
            self.assertGreater(int(geo.get("height")), 0)
        self.assertIn("R-1", vertices[0].get("value"))
        self.assertIn("Pedido acima de R$ 1.000 exige aprovação", vertices[0].get("value"))
        self.assertIn("src/orders.py:42", vertices[0].get("value"))
        self.assertIn("R-2", vertices[1].get("value"))
        self.assertNotIn("http://", xml_text)
        self.assertNotIn("https://", xml_text)

    def test_rules_escaping_and_control_chars(self):
        md = '- **R-<1>** — valor <script>alert("x")</script> & co \x00\x08 fim (`a&b`)\n'
        xml_text = docs_export.render_atlas_drawio("atlas_rules", md)
        self.assertNotIn("<script>", xml_text)
        self.assertNotIn("\x00", xml_text)
        self.assertIn("&lt;script&gt;", xml_text)
        self.assertIn("&amp;", xml_text)
        _, _, _, vertices = self._vertices(xml_text)
        self.assertEqual(len(vertices), 1)
        value = vertices[0].get("value")
        self.assertIn("R-<1>", value)
        self.assertIn('<script>alert("x")</script> & co', value)
        self.assertIn("fim", value)
        self.assertIn("a&b", value)

    def test_tech_boxes_and_empty_placeholder(self):
        xml_text = docs_export.render_atlas_drawio("atlas_tech", self.TECH_MD)
        _, diagram, _, vertices = self._vertices(xml_text)
        self.assertEqual(diagram.get("id"), "atlas_tech")
        self.assertEqual(len(vertices), 2)
        self.assertIn("api", vertices[0].get("value"))
        self.assertIn("Tipo: app", vertices[0].get("value"))
        self.assertIn("Dependências: db, fila", vertices[0].get("value"))
        self.assertIn("abc123", vertices[0].get("value"))
        self.assertIn("db", vertices[1].get("value"))
        self.assertNotEqual(vertices[0].find("mxGeometry").get("x"),
                            vertices[1].find("mxGeometry").get("x"))
        empty = docs_export.render_atlas_drawio("atlas_tech", "# Atlas\n\nNenhum componente registrado.\n")
        _, _, _, v_empty = self._vertices(empty)
        self.assertEqual(len(v_empty), 1)
        self.assertIn("Nenhum componente registrado.", v_empty[0].get("value"))

    def test_unknown_kind_raises(self):
        with self.assertRaises(ValueError):
            docs_export.render_atlas_drawio("atlas_other", "# x\n")


class RenderDocHtmlTest(unittest.TestCase):
    def test_basic_structure(self):
        html = docs_export.render_doc_html("prd", "# Title\n\nSome text.\n")
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('<html lang="pt-BR">', html)
        self.assertIn("<title>PRD</title>", html)
        self.assertIn("<h1>Title</h1>", html)
        self.assertIn("<p>Some text.</p>", html)

    def test_no_external_deps(self):
        html = docs_export.render_doc_html("trd", "# TRD\n")
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("cdn", html.lower())
        self.assertNotIn("googleapis", html)
        self.assertNotIn("cloudflare", html)

    def test_kind_titles(self):
        self.assertIn("<title>TRD</title>", docs_export.render_doc_html("trd", ""))
        self.assertIn("<title>Resumo</title>", docs_export.render_doc_html("summary", ""))
        self.assertIn("<title>Modelo de Ameaças</title>", docs_export.render_doc_html("threat", ""))

    def test_headers(self):
        html = docs_export.render_doc_html("prd", "# H1\n## H2\n### H3\n")
        self.assertIn("<h1>H1</h1>", html)
        self.assertIn("<h2>H2</h2>", html)
        self.assertIn("<h3>H3</h3>", html)

    def test_bold_italic(self):
        html = docs_export.render_doc_html("prd", "**bold** and *italic*\n")
        self.assertIn("<strong>bold</strong>", html)
        self.assertIn("<em>italic</em>", html)

    def test_inline_code(self):
        html = docs_export.render_doc_html("prd", "Use `nusm_context` here.\n")
        self.assertIn("<code>nusm_context</code>", html)

    def test_code_block(self):
        md = "```python\nprint('hello')\n```\n"
        html = docs_export.render_doc_html("prd", md)
        self.assertIn("<pre>", html)
        self.assertIn("<code", html)
        self.assertIn("print(&#x27;hello&#x27;)", html)

    def test_unordered_list(self):
        html = docs_export.render_doc_html("prd", "- item one\n- item two\n")
        self.assertIn("<ul>", html)
        self.assertIn("<li>item one</li>", html)
        self.assertIn("<li>item two</li>", html)
        self.assertIn("</ul>", html)

    def test_ordered_list(self):
        html = docs_export.render_doc_html("prd", "1. first\n2. second\n")
        self.assertIn("<ol>", html)
        self.assertIn("<li>first</li>", html)
        self.assertIn("<li>second</li>", html)
        self.assertIn("</ol>", html)

    def test_table(self):
        md = "| Col A | Col B |\n|---|---|\n| val1 | val2 |\n"
        html = docs_export.render_doc_html("prd", md)
        self.assertIn("<table>", html)
        self.assertIn("<th>Col A</th>", html)
        self.assertIn("<td>val1</td>", html)
        self.assertIn("</table>", html)

    def test_html_escaping(self):
        html = docs_export.render_doc_html("prd", "Use <script> and &amp; here.\n")
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_link(self):
        html = docs_export.render_doc_html("prd", "[docs](https://example.com)\n")
        self.assertIn('<a href="https://example.com">docs</a>', html)

    def test_inline_css_present(self):
        html = docs_export.render_doc_html("prd", "")
        self.assertIn("<style>", html)
        self.assertIn("</style>", html)
        # Inline CSS — no @import or external URL
        style_start = html.index("<style>")
        style_end = html.index("</style>")
        style = html[style_start:style_end]
        self.assertNotIn("@import", style)
        self.assertNotIn("url(http", style)


if __name__ == "__main__":
    unittest.main()
