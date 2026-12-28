"""Tests for AD-04: multi-session / multi-board with operator isolation (AC-18)."""
import json
import os
import threading
import urllib.error
import urllib.request

from nowuseeme import board, flow, paths
from nowuseeme.service import Service
from nowuseeme.store import Store, SCHEMA_VERSION
from tests.support import TempHome


class SchemaMigrationTest(TempHome):
    """M-01: board_sessions table created by migration."""

    def test_schema_version_is_7(self):
        self.assertEqual(SCHEMA_VERSION, 7)

    def test_board_sessions_table_exists_after_migration(self):
        store = Store(paths.db_path())
        rows = store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='board_sessions'"
        ).fetchall()
        store.close()
        self.assertEqual(len(rows), 1)

    def test_board_sessions_columns(self):
        store = Store(paths.db_path())
        info = store.conn.execute("PRAGMA table_info(board_sessions)").fetchall()
        store.close()
        col_names = {r["name"] for r in info}
        self.assertIn("session_id", col_names)
        self.assertIn("operator_id", col_names)
        self.assertIn("port", col_names)
        self.assertIn("token", col_names)
        self.assertIn("pid", col_names)
        self.assertIn("started_at", col_names)

    def test_port_is_unique(self):
        store = Store(paths.db_path())
        info = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='board_sessions'"
        ).fetchone()
        store.close()
        self.assertIn("UNIQUE", info["sql"].upper())

    def test_migration_from_v6_adds_board_sessions(self):
        """An existing v6 database gets board_sessions on upgrade."""
        import sqlite3, time
        from pathlib import Path
        db_path = self.home / "nusm" / "v6-upgrade.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # Build a minimal v6 schema (no board_sessions)
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO meta VALUES('schema_version','6')")
        conn.execute(
            "CREATE TABLE card_deps(card_id TEXT NOT NULL, depends_on TEXT NOT NULL, "
            "PRIMARY KEY(card_id, depends_on))")
        conn.commit()
        conn.close()
        # Open with Store -> migration runs
        store = Store(db_path)
        rows = store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='board_sessions'"
        ).fetchall()
        version = store.schema_version()
        store.close()
        self.assertEqual(version, 7)
        self.assertEqual(len(rows), 1)

    def test_migration_is_reversible_backup_created(self):
        """Migration creates a backup when backup_dir is provided and DB has data."""
        import sqlite3
        from pathlib import Path
        db_path = self.home / "nusm" / "bkup.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        backup_dir = self.home / "backups"
        # Build a minimal v6 schema with data
        conn = sqlite3.connect(str(db_path))
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO meta VALUES('schema_version','6')")
        conn.execute(
            "CREATE TABLE card_deps(card_id TEXT NOT NULL, depends_on TEXT NOT NULL, "
            "PRIMARY KEY(card_id, depends_on))")
        conn.commit()
        conn.close()
        store = Store(db_path, backup_dir=backup_dir)
        store.close()
        backups = list(backup_dir.glob("*.db"))
        self.assertGreaterEqual(len(backups), 1, "backup file should be created before migration")


class OperatorIdTest(TempHome):
    """operator_id is read from NUSM_OPERATOR env (default='default')."""

    def test_default_when_env_absent(self):
        os.environ.pop("NUSM_OPERATOR", None)
        self.assertEqual(board.get_operator_id(), "default")

    def test_reads_from_env(self):
        os.environ["NUSM_OPERATOR"] = "alice"
        try:
            self.assertEqual(board.get_operator_id(), "alice")
        finally:
            os.environ.pop("NUSM_OPERATOR", None)

    def test_empty_string_falls_back_to_default(self):
        os.environ["NUSM_OPERATOR"] = ""
        try:
            self.assertEqual(board.get_operator_id(), "default")
        finally:
            os.environ.pop("NUSM_OPERATOR", None)

    def test_state_file_per_operator(self):
        sf_default = board.state_file("default")
        sf_alice = board.state_file("alice")
        sf_bob = board.state_file("bob")
        self.assertNotEqual(sf_default, sf_alice)
        self.assertNotEqual(sf_alice, sf_bob)
        self.assertIn("default", sf_default.name)
        self.assertIn("alice", sf_alice.name)
        self.assertIn("bob", sf_bob.name)

    def test_state_file_sanitises_special_chars(self):
        sf = board.state_file("alice/evil/../../../etc")
        # Must not contain / or . (path traversal sanitised)
        self.assertNotIn("/", sf.name)
        self.assertNotIn("..", sf.name)


class TwoBoardsTest(TempHome):
    """Two board instances on different ports are isolated from each other."""

    def setUp(self):
        super().setUp()
        # Board A: operator_id='alice'
        self.store_a = Store(paths.db_path())
        svc_a = Service(self.store_a, flow.load())
        pid_a = svc_a.register_project("proj-a", str(self.home / "proj-a"))
        self.did_a = svc_a.open_demand(pid_a, "Demand A", "operator")
        self.srv_a, self.port_a, self.token_a = board.make_server(
            port=board.free_port(), token="tok-alice", operator_id="alice")
        t_a = threading.Thread(target=self.srv_a.serve_forever, daemon=True)
        t_a.start()

        # Board B: operator_id='bob' (same DB, different port+token)
        self.srv_b, self.port_b, self.token_b = board.make_server(
            port=board.free_port(), token="tok-bob", operator_id="bob")
        t_b = threading.Thread(target=self.srv_b.serve_forever, daemon=True)
        t_b.start()

    def tearDown(self):
        self.srv_a.shutdown(); self.srv_a.server_close()
        self.srv_b.shutdown(); self.srv_b.server_close()
        self.store_a.close()
        super().tearDown()

    def _get(self, port, path, token):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            headers={"X-NUSM-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, {}

    def test_different_ports(self):
        self.assertNotEqual(self.port_a, self.port_b)

    def test_alice_token_not_accepted_by_bob_board(self):
        code, _ = self._get(self.port_b, "/api/demands", self.token_a)
        self.assertEqual(code, 401)

    def test_bob_token_not_accepted_by_alice_board(self):
        code, _ = self._get(self.port_a, "/api/demands", self.token_b)
        self.assertEqual(code, 401)

    def test_alice_token_accepted_by_alice_board(self):
        code, _ = self._get(self.port_a, "/api/demands", self.token_a)
        self.assertEqual(code, 200)

    def test_bob_token_accepted_by_bob_board(self):
        code, _ = self._get(self.port_b, "/api/demands", self.token_b)
        self.assertEqual(code, 200)

    def test_make_server_stores_operator_id_on_handler(self):
        # make_server stores operator_id on the handler class
        handler_a = self.srv_a.RequestHandlerClass
        handler_b = self.srv_b.RequestHandlerClass
        self.assertEqual(getattr(handler_a, "operator_id", None), "alice")
        self.assertEqual(getattr(handler_b, "operator_id", None), "bob")


class SessionsEndpointTest(TempHome):
    """GET /sessions returns registered board sessions."""

    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.srv, self.port, self.token = board.make_server(
            port=board.free_port(), token="tok-sess", operator_id="default")
        t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        t.start()

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()
        self.store.close()
        super().tearDown()

    def _get(self, path):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            headers={"X-NUSM-Token": self.token})
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())

    def test_sessions_endpoint_returns_200(self):
        code, body = self._get("/api/sessions")
        self.assertEqual(code, 200)
        self.assertIn("sessions", body)

    def test_sessions_is_a_list(self):
        _, body = self._get("/api/sessions")
        self.assertIsInstance(body["sessions"], list)

    def test_sessions_requires_auth(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/sessions",
            headers={"X-NUSM-Token": "wrong"})
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("expected 401")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 401)

    def test_db_registered_session_appears_in_endpoint(self):
        """Directly insert a board_session row and verify GET /sessions returns it."""
        with self.store.write() as c:
            c.execute(
                "INSERT INTO board_sessions(session_id, operator_id, port, token, pid, started_at) "
                "VALUES (?,?,?,?,?,?)",
                ("brd_test001", "alice", 19999, "tok-nav", 12345, 1700000000.0))
        _, body = self._get("/api/sessions")
        ids = [s["session_id"] for s in body["sessions"]]
        self.assertIn("brd_test001", ids)
        alice_sessions = [s for s in body["sessions"] if s["operator_id"] == "alice"]
        self.assertEqual(len(alice_sessions), 1)
        self.assertEqual(alice_sessions[0]["port"], 19999)

    def test_sessions_fields(self):
        """Each session entry has the required fields."""
        with self.store.write() as c:
            c.execute(
                "INSERT INTO board_sessions(session_id, operator_id, port, token, pid, started_at) "
                "VALUES (?,?,?,?,?,?)",
                ("brd_fields01", "charlie", 29999, "tok-c", 99999, 1700000001.0))
        _, body = self._get("/api/sessions")
        charlie = next(s for s in body["sessions"] if s["session_id"] == "brd_fields01")
        for field in ("session_id", "operator_id", "port", "pid", "started_at"):
            self.assertIn(field, charlie, f"field {field!r} missing from session entry")
        # token must NOT be exposed (security: token is a credential)
        self.assertNotIn("token", charlie)
