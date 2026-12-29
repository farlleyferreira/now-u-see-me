"""AD-16: historical cycles documentation (AC-20) — M-04 cycle_snapshots, M-05 demands.is_kit_cycle."""
import io
import json
import sqlite3
import unittest
from contextlib import redirect_stderr, redirect_stdout

from nowuseeme import backup, cli, docs_export, flow, paths, report
from nowuseeme.service import Service
from nowuseeme.store import SCHEMA_VERSION, Store, is_kit_root
from tests.support import REPO, TempHome


def _run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class CycleSchemaTest(TempHome):
    def test_schema_version_is_13(self):
        self.assertEqual(SCHEMA_VERSION, 13)

    def test_cycle_snapshots_table_and_columns(self):
        store = Store(paths.db_path())
        try:
            cols = {r["name"] for r in store.conn.execute("PRAGMA table_info(cycle_snapshots)")}
            dem = {r["name"] for r in store.conn.execute("PRAGMA table_info(demands)")}
        finally:
            store.close()
        self.assertEqual(cols, {"id", "demand_id", "created_at", "prd_md", "trd_md", "report_html",
                                "decisions_json"})
        self.assertIn("is_kit_cycle", dem)

    def _legacy_v9(self):
        db = self.home / "legacy.db"
        kit = self.home / "kit"
        (kit / "src" / "nowuseeme").mkdir(parents=True)
        (kit / "src" / "nowuseeme" / "schema.sql").write_text("-- kit\n", encoding="utf-8")
        conn = sqlite3.connect(str(db))
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO meta VALUES('schema_version','9')")
        conn.execute("CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, root TEXT NOT NULL, "
                     "created_at REAL NOT NULL)")
        conn.execute("INSERT INTO projects VALUES('prj_kit','kit',?,1.0)", (str(kit),))
        conn.execute("INSERT INTO projects VALUES('prj_other','other','/tmp/other',2.0)")
        conn.execute("CREATE TABLE demands(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, title TEXT NOT NULL, "
                     "track TEXT, phase TEXT NOT NULL, status TEXT NOT NULL, branch TEXT, "
                     "risk_flags TEXT NOT NULL DEFAULT '[]', created_at REAL NOT NULL, closed_at REAL, "
                     "wip_limit INTEGER NOT NULL DEFAULT 3)")
        conn.execute("INSERT INTO demands VALUES('dem_kit','prj_kit','Kit','standard','execution','open',"
                     "'nusm/dem_kit','[]',10.0,NULL,3)")
        conn.execute("INSERT INTO demands VALUES('dem_other','prj_other','Outro','standard','execution','open',"
                     "'nusm/dem_other','[]',11.0,NULL,3)")
        conn.commit()
        conn.close()
        return db

    def test_v9_upgrade_creates_snapshot_table_marks_kit_cycles_and_backs_up(self):
        db = self._legacy_v9()
        backups = self.home / "backups"
        store = Store(db, backup_dir=backups)
        try:
            self.assertEqual(store.schema_version(), 13)
            tables = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("cycle_snapshots", tables)
            flags = {r["id"]: r["is_kit_cycle"] for r in store.conn.execute("SELECT id, is_kit_cycle FROM demands")}
            self.assertEqual(flags, {"dem_kit": 1, "dem_other": 0})
        finally:
            store.close()
        files = list(backups.glob("nowuseeme-v9-pre-migrate-*.db"))
        self.assertEqual(len(files), 1)
        bconn = sqlite3.connect(str(files[0]))
        try:
            self.assertEqual(
                bconn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "9")
            tables = {r[0] for r in bconn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("cycle_snapshots", tables)
            cols = {r[1] for r in bconn.execute("PRAGMA table_info(demands)")}
            self.assertNotIn("is_kit_cycle", cols)
        finally:
            bconn.close()

    def test_pre_migrate_backup_restores_via_backup_restore(self):
        db = self._legacy_v9()
        backups = self.home / "backups"
        store = Store(db, backup_dir=backups)
        store.close()
        files = list(backups.glob("nowuseeme-v9-pre-migrate-*.db"))
        self.assertEqual(len(files), 1)
        sidecar = files[0].with_name(files[0].name + ".sha256")
        self.assertTrue(sidecar.is_file())
        backup.restore(files[0], db, backups)
        conn = sqlite3.connect(str(db))
        try:
            self.assertEqual(
                conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "9")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("cycle_snapshots", tables)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(demands)")}
            self.assertNotIn("is_kit_cycle", cols)
        finally:
            conn.close()
        store = Store(db, backup_dir=backups)
        try:
            self.assertEqual(store.schema_version(), 13)
            tables = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("cycle_snapshots", tables)
            cols = {r[1] for r in store.conn.execute("PRAGMA table_info(demands)")}
            self.assertIn("is_kit_cycle", cols)
        finally:
            store.close()

    def test_migration_is_reversible(self):
        db = self.home / "rev.db"
        backups = self.home / "backups"
        store = Store(db, backup_dir=backups)
        store.conn.execute("DROP TABLE cycle_snapshots")
        store.conn.execute("ALTER TABLE demands DROP COLUMN is_kit_cycle")
        store.conn.execute("UPDATE meta SET value='9' WHERE key='schema_version'")
        store.close()
        store = Store(db, backup_dir=backups)
        try:
            self.assertEqual(store.schema_version(), 13)
            tables = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("cycle_snapshots", tables)
            cols = {r["name"] for r in store.conn.execute("PRAGMA table_info(demands)")}
            self.assertIn("is_kit_cycle", cols)
        finally:
            store.close()
        self.assertEqual(len(list(backups.glob("nowuseeme-v9-pre-migrate-*.db"))), 1)

    def test_kit_root_detection(self):
        self.assertTrue(is_kit_root(str(REPO)))
        kit = self.home / "kit"
        (kit / "src" / "nowuseeme").mkdir(parents=True)
        (kit / "src" / "nowuseeme" / "schema.sql").write_text("-- kit\n", encoding="utf-8")
        self.assertTrue(is_kit_root(str(kit)))
        other = self.home / "plain"
        other.mkdir()
        self.assertFalse(is_kit_root(str(other)))
        self.assertFalse(is_kit_root(None))
        self.assertFalse(is_kit_root(""))


class CycleWorkflowBase(TempHome):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "repo"
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load(), proxy_mode=False)
        self.pid = self.svc.register_project("demo", str(self.repo))
        self.did = self.svc.open_demand(self.pid, "Ciclo histórico", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def approve(self, gate, content=None):
        if content is not None:
            self.svc.save_document(self.did, gate, content, author="product-agent")
        mid = self.svc.record_operator_message(f"aprovado {gate}", "s1", self.did)
        return self.svc.decide(self.did, gate, "approved", actor="operator", message_id=mid)

    def close_card(self):
        card = self.svc.create_card(self.did, "task", "Tarefa", assignee="developer-agent",
                                    complexity="low", impact="low", risk="low", justification="arquivo x")
        crit = self.svc.add_criterion(self.did, "prd", "funciona", card_id=card, actor="planner-agent")
        self.svc.move_card(card, "dev", "developer-agent")
        self.svc.add_evidence(self.did, "commit", "diff", card_id=card, commit_sha="abc1234",
                              author="developer-agent")
        self.svc.move_card(card, "security", "developer-agent")
        self.svc.add_evidence(self.did, "security_scan", "ok", card_id=card, author="security-agent")
        self.svc.move_card(card, "qa", "security-agent")
        ev = self.svc.add_evidence(self.did, "test_result", "passed", card_id=card, author="qa-agent")
        self.svc.set_criterion(crit, "verified", ev, "qa-agent")
        self.svc.move_card(card, "validation", "qa-agent")
        return card

    def to_standard_ready(self):
        self.svc.set_track(self.did, "standard", "product-agent", "full", set())
        self.svc.save_document(self.did, "prd", "# PRD\nEscopo real", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")  # interview -> prd_review
        self.approve("prd")
        self.svc.advance_phase(self.did, "product-agent")  # -> assessment
        self.svc.advance_phase(self.did, "product-agent")  # -> trd_draft
        self.svc.save_document(self.did, "trd", "# TRD\nDecisão real", "architect-agent")
        self.svc.advance_phase(self.did, "architect-agent")  # -> trd_review
        self.approve("trd")
        self.svc.advance_phase(self.did, "architect-agent")  # -> planning
        self.svc.advance_phase(self.did, "architect-agent")  # -> plan_review
        mid = self.svc.record_operator_message("aprovado o plano", "s1", self.did)
        self.svc.decide(self.did, "plan_review", "approved", actor="operator", message_id=mid)
        self.svc.advance_phase(self.did, "architect-agent")  # -> execution
        card = self.close_card()
        self.svc.add_evidence(self.did, "architect_validation", "ok\ntrd: unchanged", card_id=card, author="architect-agent")
        self.svc.add_evidence(self.did, "product_validation", "ok", card_id=card, author="product-agent")
        self.svc.move_card(card, "done", "product-agent")
        # demand is still in validation: no snapshot yet
        self.svc.advance_phase(self.did, "manager-agent")  # execution -> validation
        self.assertIsNone(self.snapshot())
        self.svc.advance_phase(self.did, "manager-agent")  # validation -> ready_for_merge

    def to_lean_ready(self):
        self.svc.set_track(self.did, "lean", "product-agent", "texto", set())
        self.svc.save_document(self.did, "summary", "# Resumo\nEscopo enxuto", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")  # -> summary_review
        self.approve("summary")
        self.svc.advance_phase(self.did, "product-agent")  # -> execution
        card = self.close_card()
        self.svc.add_evidence(self.did, "product_validation", "ok", card_id=card, author="product-agent")
        self.svc.move_card(card, "done", "product-agent")
        self.svc.advance_phase(self.did, "manager-agent")  # -> ready_for_merge

    def snapshot(self):
        return self.store.conn.execute("SELECT * FROM cycle_snapshots WHERE demand_id=? ORDER BY created_at",
                                       (self.did,)).fetchone()


class SnapshotTest(CycleWorkflowBase):
    def test_no_snapshot_before_ready_for_merge(self):
        self.svc.set_track(self.did, "lean", "product-agent", "texto", set())
        self.svc.save_document(self.did, "summary", "# Resumo", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")
        n = self.store.conn.execute("SELECT count(*) FROM cycle_snapshots").fetchone()[0]
        self.assertEqual(n, 0)

    def test_standard_cycle_snapshot_has_prd_trd_report_decisions(self):
        self.to_standard_ready()
        row = self.snapshot()
        self.assertIsNotNone(row)
        self.assertTrue(row["id"].startswith("cyc_"))
        self.assertEqual(row["demand_id"], self.did)
        self.assertIn("Escopo real", row["prd_md"])
        self.assertIn("Decisão real", row["trd_md"])
        self.assertIn("Relatório do ciclo", row["report_html"])
        self.assertIn("Pronta para merge", row["report_html"])
        decisions = json.loads(row["decisions_json"])
        gates = [d["gate"] for d in decisions]
        self.assertEqual(gates, ["prd", "trd", "plan_review"])
        self.assertTrue(all(d["verdict"] == "approved" for d in decisions))
        self.assertEqual([d["actor"] for d in decisions], ["operator", "operator", "operator"])
        self.assertTrue(row["created_at"])
        d = self.store.conn.execute("SELECT status FROM demands WHERE id=?", (self.did,)).fetchone()
        self.assertEqual(d[0], "ready_for_merge")

    def test_lean_cycle_uses_summary_as_prd_and_has_no_trd(self):
        self.to_lean_ready()
        row = self.snapshot()
        self.assertIsNotNone(row)
        self.assertIn("Escopo enxuto", row["prd_md"])
        self.assertIsNone(row["trd_md"])
        decisions = json.loads(row["decisions_json"])
        self.assertEqual([d["gate"] for d in decisions], ["summary"])

    def test_deleting_demand_removes_its_snapshot(self):
        self.to_lean_ready()
        self.assertIsNotNone(self.snapshot())
        mid = self.svc.record_operator_message("apagar", "s1", self.did)
        self.svc.delete({"demand_id": self.did}, "manager-agent", mid)
        n = self.store.conn.execute("SELECT count(*) FROM cycle_snapshots").fetchone()[0]
        self.assertEqual(n, 0)


class ExportHistoryTest(CycleWorkflowBase):
    def test_export_history_writes_cycle_files(self):
        self.to_standard_ready()
        rc, out, err = _run_cli("export-history", "--demand", self.did)
        self.assertEqual(rc, 0, err)
        base = self.repo / "docs" / "now-u-see-me" / "history" / self.did
        self.assertIn(str(base / "prd.md"), out)
        self.assertIn("Escopo real", (base / "prd.md").read_text(encoding="utf-8"))
        self.assertIn("Decisão real", (base / "trd.md").read_text(encoding="utf-8"))
        self.assertIn("Relatório do ciclo", (base / "report.html").read_text(encoding="utf-8"))
        decisions = json.loads((base / "decisions.json").read_text(encoding="utf-8"))
        self.assertEqual([d["gate"] for d in decisions], ["prd", "trd", "plan_review"])

    def test_export_history_all_and_json(self):
        self.to_lean_ready()
        rc, out, err = _run_cli("export-history", "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["schema_version"], 1)
        self.assertTrue(data["exported"])
        base = self.repo / "docs" / "now-u-see-me" / "history" / self.did
        self.assertTrue((base / "report.html").is_file())
        self.assertFalse((base / "trd.md").exists())

    def test_export_history_without_snapshots(self):
        rc, out, err = _run_cli("export-history")
        self.assertEqual(rc, 0, err)
        self.assertIn("no cycle snapshots found", out)
        self.assertEqual(docs_export.export_history(self.store), [])

    def test_export_history_unknown_demand_is_refused(self):
        rc, out, err = _run_cli("export-history", "--demand", "dem_nao_existe")
        self.assertEqual(rc, 3)
        self.assertIn("refused (unknown_demand)", err)


class KitCycleTest(TempHome):
    def setUp(self):
        super().setUp()
        self.kit = self.home / "kit"
        (self.kit / "src" / "nowuseeme").mkdir(parents=True)
        (self.kit / "src" / "nowuseeme" / "schema.sql").write_text("-- kit\n", encoding="utf-8")
        self.other = self.home / "other"
        self.other.mkdir()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load(), proxy_mode=False)
        kit_pid = self.svc.register_project("kit", str(self.kit))
        other_pid = self.svc.register_project("outro", str(self.other))
        self.kit_did = self.svc.open_demand(kit_pid, "Ciclo do kit", "operator")
        self.other_did = self.svc.open_demand(other_pid, "Ciclo comum", "operator")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_kit_cycle_flag_is_set_automatically(self):
        flags = {r["id"]: r["is_kit_cycle"] for r in self.store.conn.execute("SELECT id, is_kit_cycle FROM demands")}
        self.assertEqual(flags, {self.kit_did: 1, self.other_did: 0})

    def test_report_kit_history_shows_only_kit_cycles(self):
        rc, out, err = _run_cli("report", "--kit-history", "--json")
        self.assertEqual(rc, 0, err)
        rows = json.loads(out)["kit_history"]
        self.assertEqual([r["demand_id"] for r in rows], [self.kit_did])
        self.assertEqual(rows[0]["title"], "Ciclo do kit")
        rc, out, err = _run_cli("report", "--kit-history")
        self.assertEqual(rc, 0, err)
        self.assertIn("Ciclo do kit", out)
        self.assertNotIn("Ciclo comum", out)
        self.assertIn("Histórico de ciclos do kit", out)

    def test_report_kit_history_includes_snapshot_metadata(self):
        # drive the kit demand to ready_for_merge (lean)
        svc, did = self.svc, self.kit_did
        svc.set_track(did, "lean", "product-agent", "texto", set())
        svc.save_document(did, "summary", "# Resumo", "product-agent")
        svc.advance_phase(did, "product-agent")
        svc.save_document(did, "summary", "# Resumo", "product-agent")
        mid = svc.record_operator_message("aprovado summary", "s1", did)
        svc.decide(did, "summary", "approved", actor="operator", message_id=mid)
        svc.advance_phase(did, "product-agent")
        card = svc.create_card(did, "task", "Tarefa", assignee="developer-agent", complexity="low",
                               impact="low", risk="low", justification="arquivo x")
        crit = svc.add_criterion(did, "prd", "funciona", card_id=card, actor="planner-agent")
        svc.move_card(card, "dev", "developer-agent")
        svc.add_evidence(did, "commit", "diff", card_id=card, commit_sha="abc1234", author="developer-agent")
        svc.move_card(card, "security", "developer-agent")
        svc.add_evidence(did, "security_scan", "ok", card_id=card, author="security-agent")
        svc.move_card(card, "qa", "security-agent")
        ev = svc.add_evidence(did, "test_result", "passed", card_id=card, author="qa-agent")
        svc.set_criterion(crit, "verified", ev, "qa-agent")
        svc.move_card(card, "validation", "qa-agent")
        svc.add_evidence(did, "product_validation", "ok", card_id=card, author="product-agent")
        svc.move_card(card, "done", "product-agent")
        svc.advance_phase(did, "manager-agent")
        rows = report.kit_history(self.store)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["demand_id"], did)
        self.assertTrue(r["snapshot_id"].startswith("cyc_"))
        self.assertTrue(r["has_prd"] and r["has_report"] and not r["has_trd"])
        self.assertEqual(r["decision_count"], 1)
        self.assertEqual(r["status"], "ready_for_merge")

    def test_report_kit_history_refuses_non_kit_demand(self):
        rc, out, err = _run_cli("report", self.other_did, "--kit-history")
        self.assertEqual(rc, 3)
        self.assertIn("refused (not_kit_cycle)", err)

    def test_report_kit_history_accepts_kit_demand_id(self):
        rc, out, err = _run_cli("report", self.kit_did, "--kit-history", "--json")
        self.assertEqual(rc, 0, err)
        rows = json.loads(out)["kit_history"]
        self.assertEqual([r["demand_id"] for r in rows], [self.kit_did])

    def test_report_requires_demand_or_kit_history(self):
        rc, out, err = _run_cli("report")
        self.assertEqual(rc, 2)
        self.assertIn("--kit-history", err)

    def test_report_kit_history_rejects_html(self):
        rc, out, err = _run_cli("report", "--kit-history", "--html")
        self.assertEqual(rc, 2)
        self.assertIn("--html", err)

    def test_report_kit_history_empty(self):
        svc = self.svc
        mid = svc.record_operator_message("apagar kit", "s1", self.kit_did)
        svc.delete({"demand_id": self.kit_did}, "manager-agent", mid)
        rc, out, err = _run_cli("report", "--kit-history")
        self.assertEqual(rc, 0, err)
        self.assertIn("Nenhum ciclo do kit registrado", out)


if __name__ == "__main__":
    unittest.main()
