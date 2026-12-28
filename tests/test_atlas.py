"""Tests for AC-10: per-project atlas generation (atlas_rules, atlas_tech)."""
import json
import sqlite3
import unittest

from nowuseeme import context, docs_export, flow, mcp_server, paths
from nowuseeme.service import Refused, Service
from nowuseeme.store import SCHEMA_VERSION, Store
from tests.support import TempHome


class AtlasSchemaMigrationTest(TempHome):
    def test_schema_version_is_13(self):
        self.assertEqual(SCHEMA_VERSION, 13)

    def test_tables_and_columns_exist(self):
        store = Store(paths.db_path())
        try:
            rules = {r["name"] for r in store.conn.execute("PRAGMA table_info(atlas_rules)")}
            tech = {r["name"] for r in store.conn.execute("PRAGMA table_info(atlas_tech)")}
        finally:
            store.close()
        self.assertTrue({"project_id", "rule_id", "text", "source", "demand_id", "updated_at"} <= rules)
        self.assertTrue({"project_id", "name", "kind", "deps", "last_seen_sha", "demand_id",
                         "updated_at"} <= tech)

    def test_v8_upgrade_creates_atlas_tables_with_backup(self):
        db = self.home / "legacy.db"
        conn = sqlite3.connect(str(db))
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO meta VALUES('schema_version','8')")
        conn.execute("CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, root TEXT NOT NULL, "
                     "created_at REAL NOT NULL)")
        conn.execute("INSERT INTO projects VALUES('prj_old','legacy','/tmp/legacy',1.0)")
        conn.commit()
        conn.close()
        backups = self.home / "backups"
        store = Store(db, backup_dir=backups)
        try:
            self.assertEqual(store.schema_version(), 13)
            names = {r[0] for r in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("atlas_rules", names)
            self.assertIn("atlas_tech", names)
            self.assertEqual(store.conn.execute("SELECT name FROM projects WHERE id='prj_old'").fetchone()[0],
                             "legacy")
        finally:
            store.close()
        files = list(backups.glob("nowuseeme-v8-pre-migrate-*.db"))
        self.assertEqual(len(files), 1)
        bconn = sqlite3.connect(str(files[0]))
        try:
            self.assertEqual(
                bconn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "8")
            tables = {r[0] for r in bconn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("atlas_rules", tables)
        finally:
            bconn.close()

    def test_migration_is_reversible(self):
        db = self.home / "rev.db"
        store = Store(db)
        store.conn.execute("DROP TABLE atlas_rules")
        store.conn.execute("DROP TABLE atlas_tech")
        store.conn.execute("UPDATE meta SET value='8' WHERE key='schema_version'")
        store.close()
        store = Store(db)
        try:
            self.assertEqual(store.schema_version(), 13)
            names = {r[0] for r in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("atlas_rules", names)
            self.assertIn("atlas_tech", names)
        finally:
            store.close()


class AtlasServiceTest(TempHome):
    RULES = [
        {"id": "R-1", "text": "Pedido acima de R$ 1.000 exige aprovação", "source": "src/orders.py:42"},
        {"text": "Cliente cancelado não pode abrir pedido", "source": "src/customers.py:9"},
    ]
    TECH = [
        {"name": "api", "kind": "app", "deps": ["db", "fila"], "last_seen_sha": "abc123"},
        {"name": "db", "kind": "database", "deps": []},
    ]

    def setUp(self):
        super().setUp()
        self.root = self.home / "proj"
        self.root.mkdir()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.pid = self.svc.register_project("Demo", str(self.root))
        self.did = self.svc.open_demand(self.pid, "Atlas", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_save_rules_stores_per_project_and_document(self):
        out = self.svc.save_atlas(self.did, "atlas_rules", self.RULES, author="scout-agent")
        self.assertEqual(out["added"], 2)
        self.assertEqual(out["updated"], 0)
        self.assertEqual(out["divergences"], [])
        rows = self.store.conn.execute(
            "SELECT rule_id, text, source, project_id, demand_id FROM atlas_rules ORDER BY rule_id").fetchall()
        ids = {r["rule_id"] for r in rows}
        self.assertIn("R-1", ids)
        auto = [r for r in rows if r["rule_id"].startswith("rul_")]
        self.assertEqual(len(auto), 1)
        self.assertEqual(len(auto[0]["rule_id"]), 16)
        for r in rows:
            self.assertEqual(r["project_id"], self.pid)
            self.assertEqual(r["demand_id"], self.did)
        doc = self.store.conn.execute(
            "SELECT content, author FROM documents WHERE demand_id=? AND kind='atlas_rules'",
            (self.did,)).fetchone()
        self.assertEqual(doc["author"], "scout-agent")
        self.assertIn("# Atlas de Regras de Negócio — Demo", doc["content"])
        self.assertIn("Pedido acima de R$ 1.000 exige aprovação", doc["content"])
        self.assertIn("src/orders.py:42", doc["content"])

    def test_save_tech_stores_json_deps(self):
        out = self.svc.save_atlas(self.did, "atlas_tech", self.TECH, author="scout-agent")
        self.assertEqual(out["added"], 2)
        row = self.store.conn.execute(
            "SELECT deps, last_seen_sha FROM atlas_tech WHERE project_id=? AND name='api'",
            (self.pid,)).fetchone()
        self.assertEqual(json.loads(row["deps"]), ["db", "fila"])
        self.assertEqual(row["last_seen_sha"], "abc123")
        doc = self.store.conn.execute(
            "SELECT content FROM documents WHERE demand_id=? AND kind='atlas_tech'", (self.did,)).fetchone()
        self.assertIn("# Atlas de Dependências Técnicas — Demo", doc["content"])
        self.assertIn("| api | app | db, fila | abc123 |", doc["content"])

    def test_reuse_across_demands_and_divergences(self):
        self.svc.save_atlas(self.did, "atlas_rules", self.RULES, author="scout-agent")
        self.svc.save_atlas(self.did, "atlas_tech", self.TECH, author="scout-agent")
        did2 = self.svc.open_demand(self.pid, "Outra", "operator")
        out = self.svc.save_atlas(did2, "atlas_rules", [
            {"id": "R-1", "text": "Regra atualizada", "source": "src/orders.py:50"},
            {"id": "R-3", "text": "Nova regra", "source": "src/x.py:1"}], author="scout-agent")
        self.assertEqual(out["added"], 1)
        self.assertEqual(out["updated"], 1)
        self.assertTrue(any(rid.startswith("rul_") for rid in out["divergences"]))
        rule1 = self.store.conn.execute(
            "SELECT text, demand_id FROM atlas_rules WHERE project_id=? AND rule_id='R-1'",
            (self.pid,)).fetchone()
        self.assertEqual(rule1["text"], "Regra atualizada")
        self.assertEqual(rule1["demand_id"], did2)
        kept = self.store.conn.execute(
            "SELECT count(*) FROM atlas_rules WHERE project_id=?", (self.pid,)).fetchone()[0]
        self.assertEqual(kept, 3)
        doc = self.store.conn.execute(
            "SELECT content FROM documents WHERE demand_id=? AND kind='atlas_rules'", (did2,)).fetchone()
        self.assertIn("Regra atualizada", doc["content"])
        self.assertIn("Nova regra", doc["content"])
        self.assertIn("Cliente cancelado", doc["content"])
        packet = context.build(self.store, did2, "scout-agent")
        atlas = packet["project"]["atlas"]
        self.assertEqual(len(atlas["atlas_rules"]), 3)
        self.assertTrue({"R-1", "R-3"} <= {r["rule_id"] for r in atlas["atlas_rules"]})
        self.assertEqual({c["name"] for c in atlas["atlas_tech"]}, {"api", "db"})
        api = [c for c in atlas["atlas_tech"] if c["name"] == "api"][0]
        self.assertEqual(api["deps"], ["db", "fila"])

    def test_tech_update_preserves_last_seen_sha_when_omitted(self):
        self.svc.save_atlas(self.did, "atlas_tech", self.TECH, author="scout-agent")
        out = self.svc.save_atlas(self.did, "atlas_tech", [
            {"name": "api", "kind": "app", "deps": ["db"]}], author="scout-agent")
        self.assertEqual(out["updated"], 1)
        self.assertEqual(out["added"], 0)
        row = self.store.conn.execute(
            "SELECT deps, last_seen_sha FROM atlas_tech WHERE project_id=? AND name='api'",
            (self.pid,)).fetchone()
        self.assertEqual(json.loads(row["deps"]), ["db"])
        self.assertEqual(row["last_seen_sha"], "abc123")

    def test_validation_refusals(self):
        with self.assertRaises(Refused):
            self.svc.save_atlas(self.did, "atlas_rules", [], author="scout-agent")
        with self.assertRaises(Refused):
            self.svc.save_atlas(self.did, "atlas_rules", [{"id": "x"}], author="scout-agent")
        with self.assertRaises(Refused):
            self.svc.save_atlas(self.did, "atlas_tech", [{"name": "api"}], author="scout-agent")
        with self.assertRaises(Refused):
            self.svc.save_atlas(self.did, "atlas_tech", [{"name": "api", "kind": "app", "deps": "db"}],
                                author="scout-agent")
        with self.assertRaises(Refused):
            self.svc.save_atlas(self.did, "other", self.RULES, author="scout-agent")

    def test_mcp_tool(self):
        self.assertIn("nusm_save_atlas", mcp_server.TOOLS)
        _, schema = mcp_server.TOOLS["nusm_save_atlas"]
        self.assertIn("atlas_rules", schema["properties"]["kind"]["enum"])
        res = mcp_server.call(self.svc, "nusm_save_atlas", {
            "demand_id": self.did, "kind": "atlas_rules", "entries": [self.RULES[0]],
            "author": "scout-agent"})
        self.assertEqual(res["added"], 1)

    def test_export_markdown_and_html(self):
        self.svc.save_atlas(self.did, "atlas_rules", self.RULES, author="scout-agent")
        self.svc.save_atlas(self.did, "atlas_tech", self.TECH, author="scout-agent")
        files = docs_export.export(self.store, self.did, self.root)
        names = [f.name for f in files]
        for expected in ("atlas_rules.md", "atlas_rules.html", "atlas_rules.drawio",
                         "atlas_tech.md", "atlas_tech.html", "atlas_tech.drawio"):
            self.assertIn(expected, names)
        rules_md = (docs_export.export_dir(self.root, self.did) / "atlas_rules.md").read_text(
            encoding="utf-8")
        self.assertIn("Atlas de Regras de Negócio", rules_md)
        rules_html = (docs_export.export_dir(self.root, self.did) / "atlas_rules.html").read_text(
            encoding="utf-8")
        self.assertIn("<title>Atlas — Regras de Negócio</title>", rules_html)
        tech_html = (docs_export.export_dir(self.root, self.did) / "atlas_tech.html").read_text(
            encoding="utf-8")
        self.assertIn("<title>Atlas — Dependências Técnicas</title>", tech_html)
        self.assertIn('<html lang="pt-BR">', rules_html)
        self.assertNotIn("https://", rules_html)

    def test_export_reuses_project_atlas_in_other_demand(self):
        self.svc.save_atlas(self.did, "atlas_rules", self.RULES, author="scout-agent")
        did2 = self.svc.open_demand(self.pid, "Sem atlas proprio", "operator")
        files = docs_export.export(self.store, did2, self.root)
        names = [f.name for f in files]
        self.assertIn("atlas_rules.md", names)
        self.assertIn("atlas_rules.html", names)
        self.assertIn("atlas_rules.drawio", names)
        md = (docs_export.export_dir(self.root, did2) / "atlas_rules.md").read_text(encoding="utf-8")
        self.assertTrue(md.startswith("<!-- nowuseeme: kind=atlas_rules version=0 sha256="))
        self.assertIn("Pedido acima de R$ 1.000 exige aprovação", md)


if __name__ == "__main__":
    unittest.main()
