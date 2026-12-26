import unittest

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
        self.assertEqual([f.name for f in files], ["prd.md"])  # agent mirrors are not exported
        text = files[0].read_text(encoding="utf-8")
        self.assertTrue(text.startswith("<!-- nowuseeme: kind=prd version=1 sha256="))
        self.assertIn("Goal: login", text)

    def test_edit_becomes_new_version(self):
        f = docs_export.export(self.store, self.did, self.root)[0]
        f.write_text(f.read_text(encoding="utf-8").replace("login", "login and logout"), encoding="utf-8")
        notes = docs_export.scan_edits(self.store, self.did, self.root, self.svc)
        self.assertEqual(notes, ["prd.md: saved as version 2"])
        row = self.store.conn.execute("SELECT author, content FROM documents WHERE kind='prd' AND version=2").fetchone()
        self.assertEqual(row["author"], "operator-edit")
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


if __name__ == "__main__":
    unittest.main()
