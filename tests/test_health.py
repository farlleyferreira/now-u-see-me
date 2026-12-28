"""Tests for CARD-HEALTH-DOCS: health page (#103) + AGENTS.md export (#65)."""
import json
import os
import sys
import unittest
from pathlib import Path

from nowuseeme import docs_export, flow, paths, report
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class HealthPageTest(TempHome):
    """Tests for compute_project_health and render_health_html."""

    def setUp(self):
        super().setUp()
        self.root = self.home / "myproject"
        self.root.mkdir()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.pid = self.svc.register_project("my project", str(self.root))
        # Two demands — set track so we can create cards
        self.did1 = self.svc.open_demand(self.pid, "Demand A", "operator")
        self.svc.set_track(self.did1, "lean", actor="operator", reason="test", risk_flags=[])
        self.store.conn.execute("UPDATE demands SET phase='execution' WHERE id=?", (self.did1,))
        self.store.conn.commit()
        self.did2 = self.svc.open_demand(self.pid, "Demand B", "operator")
        self.svc.set_track(self.did2, "lean", actor="operator", reason="test", risk_flags=[])
        self.store.conn.execute("UPDATE demands SET phase='execution' WHERE id=?", (self.did2,))
        self.store.conn.commit()
        # Cards for demand 1
        self.cid1 = self.svc.create_card(
            self.did1, "task", "Task 1", assignee="developer-agent",
            complexity="low", impact="low", risk="low", justification="test")
        self.cid2 = self.svc.create_card(
            self.did1, "task", "Task 2", assignee="qa-agent",
            complexity="low", impact="low", risk="low", justification="test")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_compute_health_global_view(self):
        data = report.compute_project_health(self.store)
        self.assertIn("initiatives", data)
        self.assertIn("members", data)
        self.assertIn("global", data)
        # 2 demands
        self.assertEqual(data["global"]["total_demands"], 2)
        self.assertIn("active_demands", data["global"])

    def test_compute_health_per_project(self):
        data = report.compute_project_health(self.store, self.pid)
        self.assertEqual(len(data["initiatives"]), 2)

    def test_compute_health_initiative_fields(self):
        data = report.compute_project_health(self.store, self.pid)
        ini = next(i for i in data["initiatives"] if i["id"] == self.did1)
        self.assertIn("title", ini)
        self.assertIn("status", ini)
        self.assertIn("phase", ini)
        self.assertIn("cards_by_column", ini)
        self.assertIn("rework", ini)
        self.assertIn("operational_failures", ini)
        self.assertIn("cycle_time_s", ini)

    def test_compute_health_member_view(self):
        data = report.compute_project_health(self.store, self.pid)
        members = data["members"]
        # developer-agent assigned to cid1
        self.assertIn("developer-agent", members)
        m = members["developer-agent"]
        self.assertIn("cards_by_column", m)
        self.assertIn("claims", m)
        self.assertIn("operational_failures", m)

    def test_compute_health_global_aggregate_counts(self):
        data = report.compute_project_health(self.store, self.pid)
        g = data["global"]
        self.assertGreaterEqual(g["total_demands"], 2)
        self.assertGreaterEqual(g["active_demands"], 0)
        self.assertIn("total_rework", g)
        self.assertIn("total_operational_failures", g)
        self.assertIn("cards_by_column", g)

    def test_compute_health_empty_project(self):
        # Project with no demands — use a distinct root
        empty_root = self.home / "emptyproject"
        empty_root.mkdir()
        pid2 = self.svc.register_project("empty-proj", str(empty_root))
        data = report.compute_project_health(self.store, pid2)
        self.assertEqual(data["global"]["total_demands"], 0)
        self.assertEqual(data["initiatives"], [])
        self.assertEqual(data["members"], {})

    def test_render_health_html_structure(self):
        data = report.compute_project_health(self.store, self.pid)
        html = report.render_health_html(data)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('<html lang="pt-BR">', html)
        self.assertIn("Saúde do projeto", html)
        self.assertIn("Saúde global", html)
        self.assertIn("Saúde por iniciativa", html)
        self.assertIn("Saúde por membro", html)
        self.assertIn("Metodologia e limitações", html)

    def test_render_health_html_no_cdn(self):
        data = report.compute_project_health(self.store, self.pid)
        html = report.render_health_html(data)
        # No external CDN references
        self.assertNotIn("cdn.jsdelivr.net", html)
        self.assertNotIn("unpkg.com", html)
        self.assertNotIn("fonts.googleapis.com", html)
        self.assertNotIn("//", html.split("<style>")[1].split("</style>")[0])

    def test_render_health_html_contains_demand_titles(self):
        data = report.compute_project_health(self.store, self.pid)
        html = report.render_health_html(data)
        self.assertIn("Demand A", html)
        self.assertIn("Demand B", html)

    def test_render_health_html_empty_data(self):
        data = report.compute_project_health(self.store, self.svc.register_project("x", str(self.root)))
        html = report.render_health_html(data)
        # Should render without error even with no data
        self.assertIn("<!doctype html>", html)
        self.assertIn("—", html)

    def test_export_health_writes_file(self):
        files = docs_export.export_health(self.store, self.root, self.pid)
        self.assertEqual(len(files), 1)
        p = files[0]
        self.assertEqual(p.name, "health.html")
        html = p.read_text(encoding="utf-8")
        self.assertIn("Saúde do projeto", html)
        self.assertTrue(html.startswith("<!doctype html>"))

    def test_export_health_global_no_project_id(self):
        files = docs_export.export_health(self.store, self.root)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].name, "health.html")

    def test_health_badge_values(self):
        self.assertEqual(report._health_badge(0), "badge-ok")
        self.assertEqual(report._health_badge(1), "badge-ok")
        self.assertEqual(report._health_badge(2), "badge-warn")
        self.assertEqual(report._health_badge(4), "badge-bad")
        self.assertEqual(report._health_badge(None), "badge-neutral")


class HealthCliTest(TempHome):
    """Test the CLI health command."""

    def setUp(self):
        super().setUp()
        self.root = self.home / "cliproject"
        self.root.mkdir()
        store = Store(paths.db_path())
        svc = Service(store, flow.load())
        self.pid = svc.register_project("cli project", str(self.root))
        svc.open_demand(self.pid, "Demo demand", "operator")
        store.close()

    def _run_cli(self, *args):
        from nowuseeme.cli import main
        return main(list(args))

    def test_health_cli_writes_html(self):
        rc = self._run_cli("health", "--root", str(self.root), "--project", self.pid)
        self.assertEqual(rc, 0)
        p = self.root / "docs" / "now-u-see-me" / "health.html"
        self.assertTrue(p.exists())
        html = p.read_text(encoding="utf-8")
        self.assertIn("Saúde do projeto", html)

    def test_health_cli_global(self):
        rc = self._run_cli("health", "--root", str(self.root))
        self.assertEqual(rc, 0)

    def test_health_cli_json(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self._run_cli("health", "--root", str(self.root), "--json")
        self.assertEqual(rc, 0)
        result = json.loads(buf.getvalue())
        self.assertIn("written", result)


class AgentsMdExportTest(TempHome):
    """Tests for export_agents_md (#65)."""

    def setUp(self):
        super().setUp()
        self.root = self.home / "agentsproject"
        self.root.mkdir()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.pid = self.svc.register_project("agents project", str(self.root))
        self.did = self.svc.open_demand(self.pid, "My demand", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_export_creates_agents_md_when_absent(self):
        agents_md = self.root / "AGENTS.md"
        self.assertFalse(agents_md.exists())
        notes = docs_export.export_agents_md(self.store, self.pid, self.root)
        self.assertTrue(agents_md.exists())
        self.assertTrue(any("AGENTS.md" in n for n in notes))

    def test_exported_block_contains_markers(self):
        docs_export.export_agents_md(self.store, self.pid, self.root)
        content = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn(docs_export._AGENTS_MD_MARKER_BEGIN, content)
        self.assertIn(docs_export._AGENTS_MD_MARKER_END, content)

    def test_exported_block_contains_project_name(self):
        docs_export.export_agents_md(self.store, self.pid, self.root)
        content = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("agents project", content)

    def test_exported_block_contains_demand_title(self):
        docs_export.export_agents_md(self.store, self.pid, self.root)
        content = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("My demand", content)

    def test_exported_block_contains_key_commands(self):
        docs_export.export_agents_md(self.store, self.pid, self.root)
        content = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("now-u-see-me status", content)
        self.assertIn("now-u-see-me health", content)
        self.assertIn("now-u-see-me board", content)

    def test_exported_block_contains_atlas_summary(self):
        docs_export.export_agents_md(self.store, self.pid, self.root)
        content = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Regras de negócio", content)
        self.assertIn("Dependências técnicas", content)

    def test_export_updates_existing_block_in_place(self):
        """Second export with changed state updates only the block, preserves user content."""
        agents_md = self.root / "AGENTS.md"
        agents_md.write_text(
            "# My custom header\n\nUser content here.\n\n"
            + docs_export._AGENTS_MD_MARKER_BEGIN + "\nOLD CONTENT\n"
            + docs_export._AGENTS_MD_MARKER_END + "\n\n## User footer\n",
            encoding="utf-8")

        docs_export.export_agents_md(self.store, self.pid, self.root)
        content = agents_md.read_text(encoding="utf-8")

        # User content preserved
        self.assertIn("My custom header", content)
        self.assertIn("User content here.", content)
        self.assertIn("User footer", content)
        # Block updated (old content gone, new content in)
        self.assertNotIn("OLD CONTENT", content)
        self.assertIn("My demand", content)

    def test_export_appends_block_when_markers_absent(self):
        agents_md = self.root / "AGENTS.md"
        agents_md.write_text("# Existing AGENTS.md\n\nSome content.\n", encoding="utf-8")
        docs_export.export_agents_md(self.store, self.pid, self.root)
        content = agents_md.read_text(encoding="utf-8")
        self.assertIn("Existing AGENTS.md", content)
        self.assertIn(docs_export._AGENTS_MD_MARKER_BEGIN, content)
        # Original content comes before the appended block
        self.assertLess(content.index("Existing AGENTS.md"),
                        content.index(docs_export._AGENTS_MD_MARKER_BEGIN))

    def test_check_raises_when_stale(self):
        agents_md = self.root / "AGENTS.md"
        agents_md.write_text(
            docs_export._AGENTS_MD_MARKER_BEGIN + "\nSTALE\n"
            + docs_export._AGENTS_MD_MARKER_END + "\n",
            encoding="utf-8")
        with self.assertRaises(ValueError):
            docs_export.export_agents_md(self.store, self.pid, self.root, check=True)

    def test_check_passes_when_up_to_date(self):
        docs_export.export_agents_md(self.store, self.pid, self.root)
        # Second check on freshly written file passes
        notes = docs_export.export_agents_md(self.store, self.pid, self.root, check=True)
        self.assertTrue(any("up to date" in n for n in notes))

    def test_check_raises_when_file_absent(self):
        with self.assertRaises(ValueError):
            docs_export.export_agents_md(self.store, self.pid, self.root, check=True)

    def test_deterministic_output(self):
        """Same state produces same block content twice."""
        notes1 = docs_export.export_agents_md(self.store, self.pid, self.root)
        content1 = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        # Remove and re-export
        (self.root / "AGENTS.md").unlink()
        docs_export.export_agents_md(self.store, self.pid, self.root)
        content2 = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(content1, content2)

    def test_export_agents_md_cli(self):
        from nowuseeme.cli import main
        rc = main(["export-agents-md", "--root", str(self.root), "--project", self.pid])
        self.assertEqual(rc, 0)
        agents_md = self.root / "AGENTS.md"
        self.assertTrue(agents_md.exists())

    def test_export_agents_md_cli_check_stale(self):
        from nowuseeme.cli import main
        agents_md = self.root / "AGENTS.md"
        agents_md.write_text(
            docs_export._AGENTS_MD_MARKER_BEGIN + "\nSTALE\n"
            + docs_export._AGENTS_MD_MARKER_END + "\n",
            encoding="utf-8")
        rc = main(["export-agents-md", "--root", str(self.root),
                   "--project", self.pid, "--check"])
        self.assertEqual(rc, 1)

    def test_export_agents_md_cli_check_up_to_date(self):
        from nowuseeme.cli import main
        # Write first
        main(["export-agents-md", "--root", str(self.root), "--project", self.pid])
        # Check passes
        rc = main(["export-agents-md", "--root", str(self.root),
                   "--project", self.pid, "--check"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
