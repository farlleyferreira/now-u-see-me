import json
import re
import threading
import urllib.error
import urllib.request

from nowuseeme import board, flow, paths
from nowuseeme.service import Refused, Service
from nowuseeme.store import Store
from tests.support import TempHome


class BoardTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.svc = Service(self.store, flow.load())
        pid = self.svc.register_project("demo", str(self.home))
        self.did = self.svc.open_demand(pid, "Rename the login button", "operator")
        self.svc.post(self.did, "product-agent", "Is it copy only? @scout-agent map index.html")
        self.srv, self.port, self.token = board.make_server(port=board.free_port(), token="tok-123")
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.store.close()
        super().tearDown()

    def req(self, path, data=None, token=True, origin=True, host=None):
        h = {}
        if token:
            h["X-NUSM-Token"] = self.token
        if data is not None:
            h["Content-Type"] = "application/json"
            if origin:
                h["Origin"] = self.base
        if host:
            h["Host"] = host
        r = urllib.request.Request(self.base + path, data=json.dumps(data).encode() if data is not None else None,
                                   headers=h, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}") if e.headers.get("Content-Type", "").startswith("application/json") else {}

    def to_summary_gate(self):
        self.svc.set_track(self.did, "lean", "product-agent", "copy change", set())
        self.svc.save_document(self.did, "summary", "# Summary\nRename Login to Sign in.", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")

    def to_prd_gate(self):
        self.svc.set_track(self.did, "standard", "product-agent", "new feature", set())
        self.svc.save_document(self.did, "prd", "# PRD\nNew feature.", "product-agent")
        self.svc.advance_phase(self.did, "product-agent")  # interview -> prd_review

    def to_trd_gate(self):
        self.svc.set_track(self.did, "standard", "product-agent", "new feature", set())
        self.store.conn.execute("UPDATE demands SET phase='trd_review' WHERE id=?", (self.did,))
        self.store.conn.commit()

    def test_requires_token(self):
        self.assertEqual(self.req("/api/demands", token=False)[0], 401)

    def test_rejects_foreign_host(self):
        self.assertEqual(self.req("/api/demands", host="evil.example:80")[0], 403)

    def test_page_sets_cookie_from_link(self):
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
        with opener.open(f"{self.base}/?t={self.token}", timeout=5) as resp:
            self.assertIn(b"Now <span>U</span> See Me", resp.read())
        with opener.open(f"{self.base}/api/demands", timeout=5) as resp:
            self.assertEqual(json.loads(resp.read())["demands"][0]["id"], self.did)

    def test_detail_shows_thread_and_agents(self):
        code, d = self.req(f"/api/demand/{self.did}")
        self.assertEqual(code, 200)
        self.assertEqual(d["messages"][0]["author"], "product-agent")
        self.assertEqual(d["demand"]["phase"], "interview")
        self.assertEqual(len(d["agents"]), 9)

    def test_approve_on_board_records_operator_decision(self):
        self.to_summary_gate()
        code, d = self.req(f"/api/demand/{self.did}")
        self.assertEqual(d["gate"]["gate"], "summary")
        self.assertFalse(d["gate"]["decided"])
        code, res = self.req("/api/decide", {"demand_id": self.did, "gate": "summary", "verdict": "approved"})
        self.assertEqual(code, 200, res)
        row = self.store.conn.execute("SELECT actor, by_proxy, doc_version FROM decisions").fetchone()
        self.assertEqual(tuple(row), ("operator", 0, 1))
        self.assertEqual(self.svc.advance_phase(self.did, "product-agent"), "execution")

    def test_post_needs_same_origin(self):
        self.to_summary_gate()
        code, _ = self.req("/api/decide", {"demand_id": self.did, "gate": "summary", "verdict": "approved"},
                           origin=False)
        self.assertEqual(code, 403)

    def test_reject_needs_reason_and_wrong_gate_refused(self):
        self.to_summary_gate()
        code, res = self.req("/api/decide", {"demand_id": self.did, "gate": "summary", "verdict": "rejected"})
        self.assertEqual((code, res["code"]), (409, "reason_missing"))
        code, res = self.req("/api/decide", {"demand_id": self.did, "gate": "trd", "verdict": "approved"})
        self.assertEqual(code, 409)
        code, res = self.req("/api/decide", {"demand_id": self.did, "gate": "summary", "verdict": "rejected",
                                             "reason": "also rename Sign up"})
        self.assertEqual(code, 200)

    def test_board_cannot_move_cards(self):
        self.assertEqual(self.req("/api/move", {"card": "x", "to": "done"})[0], 404)

    def test_gate_with_only_agent_mirror_flags_human_missing_and_hides_mirror(self):
        # Jump to prd_review via SQL to test edge case where only agent mirror exists
        # (advance_phase now requires human doc first; this tests board behavior in a manually broken state)
        self.svc.set_track(self.did, "standard", "product-agent", "new feature", set())
        self.store.conn.execute("UPDATE demands SET phase='prd_review' WHERE id=?", (self.did,))
        self.store.conn.commit()
        self.svc.save_document(self.did, "prd_agent", "AGENT MIRROR PRD ONLY CONTENT", "product-agent")
        code, d = self.req(f"/api/demand/{self.did}")
        self.assertEqual(code, 200)
        gate = d["gate"]
        self.assertEqual(gate["gate"], "prd")
        self.assertIsNone(gate["document"])
        self.assertTrue(gate["human_missing"])
        self.assertTrue(gate["agent_mirror_available"])
        self.assertTrue(gate["only_mirror"])
        self.assertNotIn("AGENT MIRROR PRD ONLY CONTENT", json.dumps(gate, ensure_ascii=False))

    def test_gate_prefers_latest_human_prd_over_newer_agent_mirror(self):
        self.to_prd_gate()
        self.svc.save_document(self.did, "prd", "HUMAN PRD VERSION TWO", "product-agent")
        self.svc.save_document(self.did, "prd_agent", "AGENT MIRROR VERSION ONE", "product-agent")
        self.svc.save_document(self.did, "prd_agent", "AGENT MIRROR VERSION TWO", "product-agent")
        self.store.conn.execute(
            "UPDATE documents SET created_at=created_at+100 WHERE demand_id=? AND kind='prd_agent'", (self.did,))
        self.store.conn.commit()
        code, d = self.req(f"/api/demand/{self.did}")
        self.assertEqual(code, 200)
        gate = d["gate"]
        self.assertFalse(gate["human_missing"])
        self.assertFalse(gate["only_mirror"])
        # version 2 is the latest human prd (version 1 saved in to_prd_gate, version 2 saved above)
        self.assertEqual(gate["document"]["version"], 2)
        self.assertEqual(gate["document"]["content"], "HUMAN PRD VERSION TWO")
        self.assertNotIn("AGENT MIRROR", json.dumps(gate, ensure_ascii=False))

    def test_gate_prefers_latest_human_trd_over_newer_agent_mirror(self):
        self.to_trd_gate()
        self.svc.save_document(self.did, "trd", "HUMAN TRD VERSION ONE", "architect-agent")
        self.svc.save_document(self.did, "trd", "HUMAN TRD VERSION TWO", "architect-agent")
        self.svc.save_document(self.did, "trd_agent", "AGENT TRD MIRROR", "architect-agent")
        self.store.conn.execute(
            "UPDATE documents SET created_at=created_at+100 WHERE demand_id=? AND kind='trd_agent'", (self.did,))
        self.store.conn.commit()
        code, d = self.req(f"/api/demand/{self.did}")
        self.assertEqual(code, 200)
        gate = d["gate"]
        self.assertEqual(gate["gate"], "trd")
        self.assertEqual(gate["document"]["version"], 2)
        self.assertEqual(gate["document"]["content"], "HUMAN TRD VERSION TWO")
        self.assertNotIn("AGENT TRD MIRROR", json.dumps(gate, ensure_ascii=False))

    def test_gate_with_only_trd_mirror_marks_human_missing(self):
        self.to_trd_gate()
        self.svc.save_document(self.did, "trd_agent", "AGENT TRD MIRROR ONLY", "architect-agent")
        code, d = self.req(f"/api/demand/{self.did}")
        self.assertEqual(code, 200)
        gate = d["gate"]
        self.assertIsNone(gate["document"])
        self.assertTrue(gate["human_missing"])
        self.assertTrue(gate["agent_mirror_available"])
        self.assertTrue(gate["only_mirror"])
        self.assertNotIn("AGENT TRD MIRROR ONLY", json.dumps(gate, ensure_ascii=False))

    def test_decide_refuses_document_missing_when_only_mirror_exists_and_records_no_message(self):
        # Jump to prd_review via SQL to test edge case where only agent mirror exists
        self.svc.set_track(self.did, "standard", "product-agent", "new feature", set())
        self.store.conn.execute("UPDATE demands SET phase='prd_review' WHERE id=?", (self.did,))
        self.store.conn.commit()
        self.svc.save_document(self.did, "prd_agent", "AGENT MIRROR ONLY", "product-agent")
        code, res = self.req("/api/decide", {"demand_id": self.did, "gate": "prd", "verdict": "approved"})
        self.assertEqual((code, res.get("code")), (409, "document_missing"))
        self.assertIn("documento", res["error"])
        n = self.store.conn.execute(
            "SELECT count(*) FROM messages WHERE demand_id=? AND session_id='board'", (self.did,)).fetchone()[0]
        self.assertEqual(n, 0)

    def test_page_warns_human_version_missing_and_mirror_not_used_for_approval(self):
        page = self.page()
        self.assertIn("versão humana", page)
        self.assertIn("espelho do agente", page)
        self.assertIn("não é usado nem exibido para aprovação", page)
        self.assertIn("human_missing", page)
        self.assertIn("only_mirror", page)

    def test_decide_function_refuses_unknown_verdict(self):
        self.to_summary_gate()
        with self.assertRaises(Refused):
            board.decide(self.svc, self.did, "summary", "approved_by_magic", None)

    def page(self) -> str:
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
        with opener.open(f"{self.base}/?t={self.token}", timeout=5) as resp:
            return resp.read().decode("utf-8")

    def test_demands_include_task_counts_per_column_and_keep_fields(self):
        epic = self.svc.create_card(self.did, "epic", "Epic")
        t1 = self.svc.create_card(self.did, "task", "Task one", parent_id=epic, complexity="low",
                                  impact="low", risk="low", justification="index.html")
        t2 = self.svc.create_card(self.did, "task", "Task two", parent_id=epic, complexity="low",
                                  impact="low", risk="low", justification="index.html")
        self.svc.create_card(self.did, "subtask", "A subtask", parent_id=t1)
        self.store.conn.execute("UPDATE cards SET column_name='dev' WHERE id=?", (t2,))
        # The epic is not a kanban column card: the sidebar must not count it.
        self.store.conn.execute("UPDATE cards SET column_name='security' WHERE id=?", (epic,))
        code, body = self.req("/api/demands")
        self.assertEqual(code, 200)
        d = body["demands"][0]
        for field in ("id", "title", "track", "phase", "status", "created_at", "project", "root",
                      "messages", "last_activity"):
            self.assertIn(field, d)
        self.assertEqual(set(d["task_counts"]), set(flow.load().card_columns))
        self.assertEqual(d["task_counts"]["planned"], 2)  # task one + subtask
        self.assertEqual(d["task_counts"]["dev"], 1)
        self.assertEqual(d["task_counts"]["security"], 0)  # epic-only column stays zero
        self.assertEqual(d["task_counts"]["done"], 0)
        self.assertEqual(sum(d["task_counts"].values()), 3)

    def test_page_is_pt_br_with_sidebar_filters_instead_of_select(self):
        page = self.page()
        self.assertIn('lang="pt-BR"', page)
        self.assertIn("Now U See Me — painel", page)
        self.assertIn('id="sidebar"', page)
        self.assertIn('id="project-filter"', page)
        self.assertIn('id="status-filter"', page)
        self.assertIn('id="demand-list"', page)
        self.assertNotIn('id="demand"', page)
        self.assertNotIn("<select id=\"demand\"", page)
        for marker in ("Carregando", "Demandas", "Projeto", "Todos os projetos", "Aberta",
                       "Pronta para merge", "Cancelada"):
            self.assertIn(marker, page)
        for var in ("var(--foreground", "var(--muted-foreground", "var(--accent",
                    "var(--border", "var(--card", "var(--background"):
            self.assertIn(var, page)
        for english in ("No demands yet", "Loading…", "Waiting for your decision", ">Approve<",
                        ">Reject<", "No cards yet", "No documents yet", "No decisions yet",
                        "Nothing said yet", "Decisions and moves", ">Thread<", ">Agents<",
                        ">Documents<"):
            self.assertNotIn(english, page)

    def test_board_decision_records_pt_br_operator_message(self):
        self.to_summary_gate()
        code, res = self.req("/api/decide", {"demand_id": self.did, "gate": "summary", "verdict": "approved"})
        self.assertEqual(code, 200, res)
        row = self.store.conn.execute(
            "SELECT text FROM messages WHERE demand_id=? AND session_id='board' ORDER BY id DESC LIMIT 1",
            (self.did,)).fetchone()
        self.assertEqual(row["text"], "Aprovado pelo painel: Resumo v1.")
        self.assertNotIn("SUMMARY", row["text"])
        self.assertNotIn("no board", row["text"])
        self.assertNotIn("v?", row["text"])

    def test_reject_decision_records_pt_br_reason_explanation(self):
        self.to_summary_gate()
        code, res = self.req("/api/decide", {"demand_id": self.did, "gate": "summary", "verdict": "rejected",
                                             "reason": "ajuste o texto"})
        self.assertEqual(code, 200, res)
        row = self.store.conn.execute(
            "SELECT text FROM messages WHERE demand_id=? AND session_id='board' ORDER BY id DESC LIMIT 1",
            (self.did,)).fetchone()
        self.assertEqual(row["text"], "Rejeitado pelo painel: Resumo v1. Motivo: ajuste o texto")

    def test_backend_errors_are_pt_br(self):
        code, body = self.req("/api/demand/nao-existe")
        self.assertEqual(code, 404)
        self.assertNotIn("no such demand", body["error"])
        code, body = self.req("/api/decide", {"demand_id": self.did, "gate": "summary", "verdict": "rejected"})
        self.assertEqual(code, 409)
        self.assertIn("motivo", body["error"])
        self.assertNotIn("say why", body["error"])
        try:
            urllib.request.urlopen(self.base + "/", timeout=5)
            self.fail("expected 401")
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8")
            self.assertIn("Abra o painel", text)

    def test_page_has_complete_pt_br_document_and_author_labels(self):
        page = self.page()
        doc_match = re.search(r"const DOC_LABEL = \{(.*?)\};", page, re.S)
        agent_match = re.search(r"const AGENT_LABEL = \{(.*?)\};", page, re.S)
        self.assertTrue(doc_match, "DOC_LABEL map not found")
        self.assertTrue(agent_match, "AGENT_LABEL map not found")
        doc_block = doc_match.group(1) if doc_match else ""
        for kind in ("prd", "prd_agent", "trd", "trd_agent", "threat", "threat_agent",
                     "atlas_rules", "atlas_tech", "summary"):
            self.assertIn(f"{kind}:", doc_block, f"DOC_LABEL is missing {kind}")
        agent_block = agent_match.group(1) if agent_match else ""
        self.assertIn('"file-edit":"edição de arquivo"', agent_block)
        for label in ("PRD (agentes)", "TRD (agentes)", "Modelo de ameaças", "Modelo de ameaças (agentes)",
                      "Regras do Atlas", "Tecnologias do Atlas", "Resumo"):
            self.assertIn(label, doc_block)
        self.assertNotIn("DOC_LABEL[k] || String(k).toUpperCase()", page)
        self.assertIn("em nome do operador", page)
        self.assertNotIn("assistente (por procuração)", page)

    def test_page_has_focus_safe_sidebar_and_accessible_controls(self):
        page = self.page()
        self.assertNotIn('id="demand-list" class="demand-list" aria-live', page)
        self.assertIn('id="sr-status"', page)
        self.assertIn("aria-live=\"polite\"", page)
        self.assertIn("aria-current", page)
        self.assertIn('"aria-current": d.id === current ? "true" : null', page)
        for status in ("", "open", "ready_for_merge", "cancelled"):
            self.assertIn(f'data-status="{status}"', page)
        self.assertIn("aria-pressed", page)
        self.assertIn("if (list.dataset.key !== listKey)", page)
        self.assertIn("list.dataset.key = listKey", page)
        self.assertIn('el("span", {class:"d-top"}', page)
        self.assertIn('el("span", {class:"d-meta"}', page)
        self.assertNotIn('el("div", {class:"d-top"}', page)
        self.assertNotIn('el("div", {class:"d-meta"}', page)

    def test_layout_theme_and_refusal_mapping(self):
        page = self.page()
        compact = page.replace(" ", "")
        self.assertIn("overflow-wrap:anywhere", compact)
        self.assertIn("min-width:0", compact)
        self.assertIn("height:var(--header-h)", compact)
        self.assertIn("white-space:nowrap", compact)
        self.assertNotIn("--panel2:var(--background", compact)

    def test_refusals_leak_no_english_and_do_not_record_message(self):
        code, body = self.req("/api/decide", {"demand_id": "dem_nao_existe", "gate": "summary",
                                              "verdict": "approved"})
        self.assertEqual(code, 409)
        self.assertEqual(body["code"], "unknown_demand")
        self.assertIn("demanda não encontrada", body["error"])
        self.assertNotIn("no demand", body["error"])

        # Advance to summary_review without writing the summary document via SQL
        # (advance_phase now blocks this; test verifies board refusal for a manually broken state)
        self.svc.set_track(self.did, "lean", "product-agent", "copy change", set())
        self.store.conn.execute("UPDATE demands SET phase='summary_review' WHERE id=?", (self.did,))
        self.store.conn.commit()
        code, body = self.req("/api/decide", {"demand_id": self.did, "gate": "summary",
                                              "verdict": "approved"})
        self.assertEqual(code, 409)
        self.assertEqual(body["code"], "document_missing")
        self.assertIn("documento", body["error"])
        self.assertNotIn("no summary document", body["error"])
        n = self.store.conn.execute(
            "SELECT count(*) FROM messages WHERE demand_id=? AND session_id='board'", (self.did,)).fetchone()[0]
        self.assertEqual(n, 0)
        for code in ("unknown_demand", "wrong_phase", "invalid", "document_missing", "not_operator",
                     "message_used", "not_an_approval", "condition_missing"):
            self.assertIn(code, board.REFUSAL_MESSAGES)
            self.assertTrue(board.REFUSAL_MESSAGES[code].strip())
