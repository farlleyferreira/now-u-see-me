import json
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
        self.svc.advance_phase(self.did, "product-agent")
        self.svc.save_document(self.did, "summary", "# Summary\nRename Login to Sign in.", "product-agent")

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
        code, body = self.req("/api/demands")
        self.assertEqual(code, 200)
        d = body["demands"][0]
        for field in ("id", "title", "track", "phase", "status", "created_at", "project", "root",
                      "messages", "last_activity"):
            self.assertIn(field, d)
        self.assertEqual(set(d["task_counts"]), set(flow.load().card_columns))
        self.assertEqual(d["task_counts"]["planned"], 1)
        self.assertEqual(d["task_counts"]["dev"], 1)
        self.assertEqual(d["task_counts"]["done"], 0)
        self.assertEqual(sum(d["task_counts"].values()), 2)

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
        self.assertIn("Aprovado no board: SUMMARY v1", row["text"])
        self.assertNotIn("Approved on the board", row["text"])

    def test_reject_decision_records_pt_br_reason_explanation(self):
        self.to_summary_gate()
        code, res = self.req("/api/decide", {"demand_id": self.did, "gate": "summary", "verdict": "rejected",
                                             "reason": "ajuste o texto"})
        self.assertEqual(code, 200, res)
        row = self.store.conn.execute(
            "SELECT text FROM messages WHERE demand_id=? AND session_id='board' ORDER BY id DESC LIMIT 1",
            (self.did,)).fetchone()
        self.assertIn("Rejeitado no board: SUMMARY v1. Motivo: ajuste o texto", row["text"])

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
            self.assertIn("Abra o board", text)
