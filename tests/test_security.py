"""Tests for AC-12: security hardening, secret scanning triage, severity policy, threat model storage
and FINDING-M16 (atlas secret masking)."""
import hashlib
import io
import json
import sqlite3
import unittest
from contextlib import redirect_stderr, redirect_stdout

from nowuseeme import backup, cli, context, docs_export, flow, mcp_server, paths, security
from nowuseeme.service import Refused, Service
from nowuseeme.store import SCHEMA_VERSION, Store
from tests.support import REPO, TempHome


def fake_github():
    return "ghp_" + "x" * 24


def fake_anthropic():
    return "sk-ant-" + "y" * 24


def fake_aws():
    return "AKIA" + "A" * 16


def fake_password():
    return "password=" + "hunter2"


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class SecretScanTest(TempHome):
    def test_scan_text_masks_every_secret_shape(self):
        tok = fake_github()
        ant = fake_anthropic()
        pw = fake_password()
        raw_url_pw = "pw" + "value"
        url = "https://" + "user:" + raw_url_pw + "@host/x"
        text = f"linha 1 ok\nuse {tok} e {ant}\n{pw}\n{url}\n"
        findings = security.scan_text(text, path="src/app.py")
        self.assertGreaterEqual(len(findings), 4)
        joined = json.dumps(findings, ensure_ascii=False)
        for raw in (tok, ant, "hunter2", raw_url_pw):
            self.assertNotIn(raw, joined)
        self.assertIn("***", joined)
        patterns = {f["pattern"] for f in findings}
        self.assertIn("github_token", patterns)
        self.assertIn("anthropic_key", patterns)
        self.assertIn("secret_assignment", patterns)
        self.assertIn("url_credentials", patterns)
        for f in findings:
            self.assertIn(f["severity"], security.SEVERITIES)
            self.assertEqual(len(f["fingerprint"]), 16)
            self.assertTrue(f["redacted"])
        lines = {f["pattern"]: f["line"] for f in findings}
        self.assertEqual(lines["github_token"], 2)
        # Deterministic fingerprint for the same pattern + location; changes with another path.
        a = security.scan_text(f"x {tok}", path="a.py")[0]["fingerprint"]
        b = security.scan_text(f"x {tok}", path="a.py")[0]["fingerprint"]
        c = security.scan_text(f"x {tok}", path="b.py")[0]["fingerprint"]
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_scan_path_skips_vendor_binary_and_large_files(self):
        root = self.home / "scan"
        (root / "src").mkdir(parents=True)
        (root / ".git").mkdir()
        (root / "src" / "ok.py").write_text("print('hello')\n", encoding="utf-8")
        (root / "src" / "leak.py").write_text(f"KEY = '{fake_github()}'\n", encoding="utf-8")
        (root / ".git" / "config").write_text(f"cred={fake_github()}\n", encoding="utf-8")
        (root / "blob.bin").write_bytes(b"\x00\x01" + fake_github().encode())
        res = security.scan_path(root)
        self.assertEqual(res["scanned"], 2)  # ok.py + leak.py only
        self.assertEqual([f["path"] for f in res["findings"]], ["src/leak.py"])
        json.dumps(res)  # JSON serialisable and masked
        self.assertNotIn(fake_github(), json.dumps(res))

    def test_scan_path_single_file_and_missing_path(self):
        f = self.home / "one.txt"
        f.write_text(f"aws {fake_aws()}\n", encoding="utf-8")
        res = security.scan_path(f)
        self.assertEqual(res["scanned"], 1)
        self.assertEqual(res["findings"][0]["path"], "one.txt")
        self.assertEqual(res["findings"][0]["severity"], "high")
        with self.assertRaises(FileNotFoundError):
            security.scan_path(self.home / "missing")

    def test_cli_secret_scan_masked_exit_codes_and_json(self):
        root = self.home / "cli-scan"
        root.mkdir()
        leak = fake_github()
        (root / "a.py").write_text(f"tok = '{leak}'\n", encoding="utf-8")
        rc, out, err = run_cli("secret-scan", str(root))
        self.assertEqual(rc, 1)
        self.assertIn("mascarados", out)
        self.assertIn("***", out)
        self.assertNotIn(leak, out + err)
        rc, out, _ = run_cli("secret-scan", str(root), "--json")
        self.assertEqual(rc, 1)
        data = json.loads(out)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["findings"][0]["pattern"], "github_token")
        self.assertNotIn(leak, out)
        clean = self.home / "clean"
        clean.mkdir()
        (clean / "ok.py").write_text("x = 1\n", encoding="utf-8")
        rc, out, _ = run_cli("secret-scan", str(clean))
        self.assertEqual(rc, 0)
        self.assertIn("Nenhum segredo encontrado", out)


class SecurityBase(TempHome):
    def setUp(self):
        super().setUp()
        self.root = self.home / "proj"
        self.root.mkdir()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        self.pid = self.svc.register_project("Demo", str(self.root))
        self.did = self.svc.open_demand(self.pid, "Seguranca", "operator")
        self.svc.set_track(self.did, "lean", "product-agent", "small", set())
        self.svc.save_document(self.did, "summary", "# Resumo\nok", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")
        mid = self.svc.record_operator_message("aprovo", "s1", self.did)
        self.svc.decide(self.did, "summary", "approved", "operator", message_id=mid)
        self.svc.advance_phase(self.did, "product-agent")  # execution
        self.card = self.svc.create_card(
            self.did, "task", "Endpoint", assignee="developer-agent", complexity="low", impact="low",
            risk="low", justification="changes app.py")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def to_security(self):
        self.svc.move_card(self.card, "dev", actor="developer-agent")
        self.svc.add_evidence(self.did, "commit", "diff", card_id=self.card, commit_sha="a" * 40,
                              author="developer-agent")
        self.svc.move_card(self.card, "security", actor="developer-agent")
        self.scan = self.svc.add_evidence(self.did, "security_scan", "ok", card_id=self.card,
                                          author="security-agent")


class SecurityFindingSeverityTest(SecurityBase):
    def add(self, severity="high", kind="secret", detail=None, location=None, card=True):
        return self.svc.add_security_finding(
            self.did, kind, severity, detail or "achado de teste", "security-agent",
            card_id=self.card if card else None, location=location)

    def test_finding_write_role_validation_and_masking(self):
        self.to_security()
        with self.assertRaises(Refused) as cm:
            self.svc.add_security_finding(self.did, "secret", "high", "x", "developer-agent")
        self.assertEqual(cm.exception.code, "wrong_role")
        with self.assertRaises(Refused) as cm:
            self.svc.add_security_finding(self.did, "nope", "high", "x", "security-agent")
        self.assertEqual(cm.exception.code, "invalid")
        with self.assertRaises(Refused) as cm:
            self.svc.add_security_finding(self.did, "secret", "urgent", "x", "security-agent")
        self.assertEqual(cm.exception.code, "invalid")
        with self.assertRaises(Refused) as cm:
            self.svc.add_security_finding(self.did, "secret", "high", "   ", "security-agent")
        self.assertEqual(cm.exception.code, "invalid")
        tok = fake_github()
        fid = self.add("high", "secret", detail=f"valor {tok} vazou", location=f"src/a.py:1 {tok}")
        row = self.store.conn.execute("SELECT * FROM security_findings WHERE id=?", (fid,)).fetchone()
        self.assertEqual(row["status"], "open")
        self.assertEqual(row["created_by"], "security-agent")
        self.assertNotIn(tok, row["detail"])
        self.assertNotIn(tok, row["location"])
        self.assertIn("***", row["detail"])
        self.assertIn("***", row["location"])
        # Context carries the finding and severity policy, still masked.
        packet = context.build(self.store, self.did, "security-agent", self.card)
        self.assertEqual(len(packet["task"]["security_findings"]), 1)
        self.assertTrue(packet["project"]["security_policy"]["high"]["blocks_card"])
        self.assertFalse(packet["project"]["security_policy"]["medium"]["blocks_card"])
        rendered = context.render(packet)
        self.assertNotIn(tok, rendered)
        self.assertIn("***", rendered)

    def test_open_high_or_critical_blocks_security_to_qa_until_triaged(self):
        self.to_security()
        fid = self.add("critical")
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.card, "qa", actor="security-agent")
        self.assertEqual(cm.exception.code, "security_finding_open")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "accepted", "security-agent", accepted_by="operator")
        self.assertEqual(cm.exception.code, "acceptance_required")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "accepted", "security-agent", note="aceito")
        self.assertEqual(cm.exception.code, "acceptance_required")
        # FINDING-M17: security-agent cannot accept a blocking finding, even via free-text accepted_by.
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "accepted", "security-agent", accepted_by="operator",
                                    note="risco aceito pelo dono")
        self.assertEqual(cm.exception.code, "operator_required")
        row = self.store.conn.execute("SELECT * FROM security_findings WHERE id=?", (fid,)).fetchone()
        self.assertEqual((row["status"], row["acceptance_by"]), ("open", None))
        with self.assertRaises(Refused) as cm:
            self.svc.move_card(self.card, "qa", actor="security-agent")
        self.assertEqual(cm.exception.code, "security_finding_open")
        self.svc.triage_finding(fid, "accepted", "operator", accepted_by="operator",
                                note="risco aceito pelo dono")
        row = self.store.conn.execute("SELECT * FROM security_findings WHERE id=?", (fid,)).fetchone()
        self.assertEqual((row["status"], row["acceptance_by"]), ("accepted", "operator"))
        self.assertIn("dono", row["acceptance_note"])
        self.svc.move_card(self.card, "qa", actor="security-agent")
        self.assertEqual(
            self.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (self.card,)).fetchone()[0], "qa")

    def test_medium_and_low_findings_do_not_block(self):
        self.to_security()
        self.add("medium", kind="dependency", detail="dependencia antiga", card=False)
        self.add("low", kind="other", detail="sugestao de estilo", card=False)
        self.svc.move_card(self.card, "qa", actor="security-agent")
        self.assertEqual(
            self.store.conn.execute("SELECT column_name FROM cards WHERE id=?", (self.card,)).fetchone()[0], "qa")

    def test_resolved_requires_evidence_and_unblocks(self):
        self.to_security()
        fid = self.add("high", "injection", detail="SQL concatenado")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "resolved", "security-agent")
        self.assertEqual(cm.exception.code, "missing_evidence")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "resolved", "security-agent", evidence_id="evd_missing")
        self.assertEqual(cm.exception.code, "missing_evidence")
        ev = self.svc.add_evidence(self.did, "finding_resolved", "parametrizado", card_id=self.card,
                                   author="security-agent")
        self.svc.triage_finding(fid, "resolved", "security-agent", evidence_id=ev)
        row = self.store.conn.execute("SELECT status, evidence_id FROM security_findings WHERE id=?",
                                      (fid,)).fetchone()
        self.assertEqual(tuple(row), ("resolved", ev))
        self.svc.move_card(self.card, "qa", actor="security-agent")

    def test_finding_m17_blocking_acceptance_requires_operator(self):
        self.to_security()
        for severity in ("critical", "high"):
            with self.subTest(severity=severity):
                fid = self.add(severity)
                for accepted_by in ("operator", "security-agent"):
                    with self.assertRaises(Refused) as cm:
                        self.svc.triage_finding(fid, "accepted", "security-agent",
                                                accepted_by=accepted_by, note="auto aceite")
                    self.assertEqual(cm.exception.code, "operator_required")
                with self.assertRaises(Refused) as cm:
                    self.svc.triage_finding(fid, "accepted", "operator", accepted_by="security-agent",
                                            note="aceite do dono")
                self.assertEqual(cm.exception.code, "operator_required")
                row = self.store.conn.execute(
                    "SELECT status, acceptance_by FROM security_findings WHERE id=?", (fid,)).fetchone()
                self.assertEqual((row["status"], row["acceptance_by"]), ("open", None))
                self.svc.triage_finding(fid, "accepted", "operator", accepted_by="operator",
                                        note="risco aceito pelo operador")
                row = self.store.conn.execute(
                    "SELECT status, acceptance_by FROM security_findings WHERE id=?", (fid,)).fetchone()
                self.assertEqual((row["status"], row["acceptance_by"]), ("accepted", "operator"))

    def test_finding_m17_medium_low_acceptance_keeps_current_actors(self):
        self.to_security()
        for severity in ("medium", "low"):
            with self.subTest(severity=severity):
                fid = self.add(severity, kind="other", detail="risco baixo", card=False)
                self.svc.triage_finding(fid, "accepted", "security-agent", accepted_by="operator",
                                        note="aceite registrado")
                row = self.store.conn.execute(
                    "SELECT status, acceptance_by FROM security_findings WHERE id=?", (fid,)).fetchone()
                self.assertEqual((row["status"], row["acceptance_by"]), ("accepted", "operator"))
                self.svc.triage_finding(fid, "accepted", "operator", accepted_by="operator",
                                        note="aceite do operador")

    def test_secret_triage_statuses_and_actor_roles(self):
        self.to_security()
        fid = self.add("high", "secret")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "nope", "security-agent")
        self.assertEqual(cm.exception.code, "invalid")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "redacted", "developer-agent")
        self.assertEqual(cm.exception.code, "wrong_role")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "accepted", "security-agent", accepted_by="", note="x")
        self.assertEqual(cm.exception.code, "acceptance_required")
        # FINDING-L28: clearing a blocking finding needs a note, and evidence unless the operator decides.
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "false_positive", "security-agent")
        self.assertEqual(cm.exception.code, "note_required")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "false_positive", "security-agent", note="valor ficticio de teste")
        self.assertEqual(cm.exception.code, "missing_evidence")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding(fid, "redacted", "security-agent", note="removido do codigo")
        self.assertEqual(cm.exception.code, "missing_evidence")
        ev = self.svc.add_evidence(self.did, "security_scan", "valor ficticio confirmado", card_id=self.card,
                                   author="security-agent")
        self.svc.triage_finding(fid, "false_positive", "security-agent", note="valor ficticio de teste",
                                evidence_id=ev)
        self.assertEqual(self.store.conn.execute("SELECT status FROM security_findings WHERE id=?",
                                                 (fid,)).fetchone()[0], "false_positive")
        self.svc.triage_finding(fid, "redacted", "security-agent", note="removido do codigo", evidence_id=ev)
        self.assertEqual(self.store.conn.execute("SELECT status FROM security_findings WHERE id=?",
                                                 (fid,)).fetchone()[0], "redacted")
        self.svc.triage_finding(fid, "false_positive", "operator", note="decisao do operador")
        self.svc.triage_finding(fid, "accepted", "operator", accepted_by="operator", note="aceite do dono")
        self.assertEqual(self.store.conn.execute("SELECT status FROM security_findings WHERE id=?",
                                                 (fid,)).fetchone()[0], "accepted")
        with self.assertRaises(Refused) as cm:
            self.svc.triage_finding("fnd_missing", "open", "security-agent")
        self.assertEqual(cm.exception.code, "invalid")


class AtlasMaskingTest(SecurityBase):
    """FINDING-M16: save_atlas masks raw text/source/name/kind/deps; render masks legacy rows too."""

    def test_save_atlas_masks_tables_document_context_and_exports(self):
        tok_rule = fake_github()
        tok_src = fake_anthropic()
        tok_name = fake_github()
        tok_kind = fake_anthropic()
        tok_dep = fake_aws()
        pw = fake_password()
        self.svc.save_atlas(self.did, "atlas_rules", [
            {"id": "R-1", "text": f"Regra com {pw} e {tok_rule}", "source": f"src/a.py {tok_src}"},
        ], author="scout-agent")
        self.svc.save_atlas(self.did, "atlas_tech", [
            {"name": tok_name, "kind": f"app {tok_kind}", "deps": [tok_dep]},
        ], author="scout-agent")
        raws = (tok_rule, tok_src, tok_name, tok_kind, tok_dep, "hunter2")
        rows_rules = self.store.conn.execute("SELECT * FROM atlas_rules").fetchall()
        rows_tech = self.store.conn.execute("SELECT * FROM atlas_tech").fetchall()
        blob = json.dumps([dict(r) for r in rows_rules] + [dict(r) for r in rows_tech], ensure_ascii=False)
        doc = self.store.conn.execute("SELECT content FROM documents WHERE kind='atlas_rules'").fetchone()[0]
        for raw in raws:
            self.assertNotIn(raw, blob)
            self.assertNotIn(raw, doc)
        self.assertIn("***", doc)
        self.assertIn("***", blob)
        packet = context.build(self.store, self.did, "scout-agent")
        rendered_ctx = context.render(packet)
        for raw in raws:
            self.assertNotIn(raw, rendered_ctx)
        files = docs_export.export(self.store, self.did, self.root)
        for p in files:
            if p.suffix in (".md", ".html"):
                text = p.read_text(encoding="utf-8")
                for raw in raws:
                    self.assertNotIn(raw, text, f"{raw} leaked in {p.name}")

    def test_render_and_context_mask_legacy_unmasked_rows(self):
        tok_rule = fake_github()
        tok_src = fake_anthropic()
        tok_tech = fake_aws()
        self.store.conn.execute(
            "INSERT INTO atlas_rules(project_id, rule_id, text, source, demand_id, updated_at) VALUES(?,?,?,?,?,?)",
            (self.pid, "R-RAW", f"legado {tok_rule}", f"src/x.py {tok_src}", self.did, 1.0))
        self.store.conn.execute(
            "INSERT INTO atlas_tech(project_id, name, kind, deps, last_seen_sha, demand_id, updated_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (self.pid, "rawcomp", f"app {tok_tech}", json.dumps([tok_tech]), None, self.did, 1.0))
        for kind in ("atlas_rules", "atlas_tech"):
            md = docs_export.render_atlas_markdown(self.store, self.pid, kind)
            for raw in (tok_rule, tok_src, tok_tech):
                self.assertNotIn(raw, md)
            self.assertIn("***", md)
        packet = context.build(self.store, self.did, "scout-agent")
        rendered = context.render(packet)
        for raw in (tok_rule, tok_src, tok_tech):
            self.assertNotIn(raw, rendered)
        files = docs_export.export(self.store, self.did, self.root)
        for p in files:
            if p.suffix in (".md", ".html"):
                text = p.read_text(encoding="utf-8")
                for raw in (tok_rule, tok_src, tok_tech):
                    self.assertNotIn(raw, text, f"{raw} leaked in {p.name}")


class ThreatModelTest(TempHome):
    def test_schema_version_is_13_and_tables_exist(self):
        self.assertEqual(SCHEMA_VERSION, 13)
        store = Store(paths.db_path())
        try:
            tm = {r["name"] for r in store.conn.execute("PRAGMA table_info(threat_models)")}
            sf = {r["name"] for r in store.conn.execute("PRAGMA table_info(security_findings)")}
        finally:
            store.close()
        self.assertTrue({"id", "demand_id", "version", "content", "sha256", "author", "created_at"} <= tm)
        self.assertTrue({"id", "demand_id", "card_id", "kind", "severity", "status", "location", "detail",
                         "acceptance_by", "acceptance_note", "evidence_id", "created_by", "created_at",
                         "updated_at"} <= sf)

    def test_v10_upgrade_backup_restore_sidecar_and_reversal(self):
        db = self.home / "legacy10.db"
        conn = sqlite3.connect(str(db))
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO meta VALUES('schema_version','10')")
        conn.execute("CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, root TEXT NOT NULL, "
                     "created_at REAL NOT NULL)")
        conn.execute("INSERT INTO projects VALUES('prj_old','legacy','/tmp/legacy',1.0)")
        conn.commit()
        conn.close()
        backups = self.home / "backups"
        store = Store(db, backup_dir=backups)
        try:
            self.assertEqual(store.schema_version(), 13)
            names = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("threat_models", names)
            self.assertIn("security_findings", names)
            self.assertEqual(store.conn.execute("SELECT name FROM projects WHERE id='prj_old'").fetchone()[0],
                             "legacy")
        finally:
            store.close()
        files = list(backups.glob("nowuseeme-v10-pre-migrate-*.db"))
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].with_name(files[0].name + ".sha256").is_file())
        bconn = sqlite3.connect(str(files[0]))
        try:
            self.assertEqual(
                bconn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "10")
            tables = {r[0] for r in bconn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("threat_models", tables)
            self.assertNotIn("security_findings", tables)
        finally:
            bconn.close()
        backup.restore(files[0], db, backups)
        conn = sqlite3.connect(str(db))
        try:
            self.assertEqual(
                conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "10")
        finally:
            conn.close()
        store = Store(db, backup_dir=backups)
        try:
            self.assertEqual(store.schema_version(), 13)
        finally:
            store.close()

    def test_migration_is_reversible(self):
        db = self.home / "rev.db"
        store = Store(db)
        store.conn.execute("DROP TABLE threat_models")
        store.conn.execute("DROP TABLE security_findings")
        store.conn.execute("UPDATE meta SET value='10' WHERE key='schema_version'")
        store.close()
        store = Store(db)
        try:
            self.assertEqual(store.schema_version(), 13)
            names = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("threat_models", names)
            self.assertIn("security_findings", names)
        finally:
            store.close()


class ThreatModelServiceTest(SecurityBase):
    ENTRY = {
        "category": "information_disclosure",
        "threat": "chave em log",
        "boundary": "API -> banco",
        "mitigation": "mascarar antes de gravar",
        "severity": "high",
        "acceptance": "risco aceito em revisão",
        "accepted_by": "operator",
    }

    def test_save_threat_model_versioned_masked_document_and_context(self):
        tok = fake_github()
        entry = dict(self.ENTRY, threat=f"chave {tok} exposta em log")
        out = self.svc.save_threat_model(self.did, [entry], author="security-agent")
        self.assertEqual(out["version"], 1)
        self.assertEqual(out["document_version"], 1)
        self.assertEqual(out["threats"], 1)
        self.assertEqual(out["severity_counts"]["high"], 1)
        row = self.store.conn.execute("SELECT * FROM threat_models WHERE demand_id=? AND version=1",
                                      (self.did,)).fetchone()
        self.assertNotIn(tok, row["content"])
        self.assertIn("***", row["content"])
        self.assertEqual(row["sha256"], hashlib.sha256(row["content"].encode("utf-8")).hexdigest())
        parsed = json.loads(row["content"])
        self.assertEqual(parsed[0]["category"], "information_disclosure")
        self.assertEqual(parsed[0]["severity"], "high")
        doc = self.svc.latest_document(self.did, "threat")
        self.assertIn("# Modelo de Ameaças — Seguranca", doc["content"])
        self.assertIn("Divulgação de informação", doc["content"])
        self.assertIn("***", doc["content"])
        self.assertNotIn(tok, doc["content"])
        packet = context.build(self.store, self.did, "security-agent")
        self.assertEqual(packet["project"]["threat_model"]["version"], 1)
        self.assertNotIn(tok, context.render(packet))
        files = docs_export.export(self.store, self.did, self.root)
        names = {f.name for f in files}
        self.assertIn("threat.md", names)
        self.assertIn("threat.html", names)
        html = (docs_export.export_dir(self.root, self.did) / "threat.html").read_text(encoding="utf-8")
        self.assertIn("<title>Modelo de Ameaças</title>", html)
        self.assertNotIn(tok, html)
        # Second version increments; context shows the latest.
        out2 = self.svc.save_threat_model(self.did, [
            {"category": "spoofing", "threat": "token forjado", "mitigation": "assinar sessão",
             "severity": "medium"}], author="security-agent")
        self.assertEqual(out2["version"], 2)
        self.assertEqual(out2["document_version"], 2)
        self.assertEqual(context.build(self.store, self.did, "security-agent")["project"]["threat_model"]
                         ["version"], 2)

    def test_threat_model_validation_refusals(self):
        bad = [
            [],
            "not-a-list",
            [{"category": "nope", "threat": "t", "mitigation": "m", "severity": "high"}],
            [{"category": "spoofing", "threat": "", "mitigation": "m", "severity": "high"}],
            [{"category": "spoofing", "threat": "t", "mitigation": " ", "severity": "high"}],
            [{"category": "spoofing", "threat": "t", "mitigation": "m", "severity": "urgent"}],
            [{"category": "spoofing", "threat": "t", "mitigation": "m", "severity": "critical",
              "acceptance": "aceito sem responsavel"}],
        ]
        for entries in bad:
            with self.subTest(entries=entries):
                with self.assertRaises(Refused) as cm:
                    self.svc.save_threat_model(self.did, entries)
                self.assertEqual(cm.exception.code, "invalid")
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM threat_models").fetchone()[0], 0)

    def test_mcp_tools_and_demand_delete_cleanup(self):
        for name in ("nusm_save_threat_model", "nusm_add_security_finding", "nusm_triage_finding"):
            self.assertIn(name, mcp_server.TOOLS)
        res = mcp_server.call(self.svc, "nusm_save_threat_model", {
            "demand_id": self.did, "entries": [self.ENTRY], "author": "security-agent"})
        self.assertEqual(res["version"], 1)
        out = mcp_server.call(self.svc, "nusm_add_security_finding", {
            "demand_id": self.did, "kind": "secret", "severity": "high",
            "detail": f"token {fake_github()}", "actor": "security-agent", "card_id": self.card,
            "location": "src/a.py:1"})
        fid = out["finding_id"]
        self.assertEqual(self.store.conn.execute("SELECT status FROM security_findings WHERE id=?",
                                                 (fid,)).fetchone()[0], "open")
        with self.assertRaises(Refused) as cm:
            mcp_server.call(self.svc, "nusm_triage_finding", {
                "finding_id": fid, "status": "accepted", "actor": "security-agent",
                "accepted_by": "operator", "note": "aceite do dono"})
        self.assertEqual(cm.exception.code, "operator_required")
        tri = mcp_server.call(self.svc, "nusm_triage_finding", {
            "finding_id": fid, "status": "accepted", "actor": "operator",
            "accepted_by": "operator", "note": "aceite do dono"})
        self.assertEqual(tri["status"], "accepted")
        order = self.svc.record_operator_message("apagar dados da demanda", "s1", self.did)
        self.svc.delete({"demand_id": self.did}, "manager-agent", order)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM threat_models").fetchone()[0], 0)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM security_findings").fetchone()[0], 0)


class SecurityDocsTest(unittest.TestCase):
    def test_ac12_documentation_present_in_pt_br(self):
        docs = REPO / "docs" / "security"
        expected = {
            "irreversible-actions.md": ("force-push", "rm -rf", "migração", "aprovação"),
            "secret-scanning-triage.md": ("redacted", "false_positive", "accepted", "aceite", "mask"),
            "severity-policy.md": ("critical", "high", "medium", "low", "Bloqueia", "security_finding_open"),
            "threat-model.md": ("STRIDE", "threat_models", "nusm_save_threat_model", "accepted_by"),
        }
        for name, needles in expected.items():
            p = docs / name
            self.assertTrue(p.is_file(), f"missing {p}")
            text = p.read_text(encoding="utf-8")
            for needle in needles:
                self.assertIn(needle, text, f"{needle!r} missing from {name}")


if __name__ == "__main__":
    unittest.main()
