"""Tests for AD-04: multi-session / multi-board with operator isolation (AC-18)."""
import hashlib
import http.client
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from nowuseeme import board, flow, paths
from nowuseeme.service import Service
from nowuseeme.store import Store, SCHEMA_VERSION
from tests.support import SRC, TempHome


class SchemaMigrationTest(TempHome):
    """M-01: board_sessions table created by migration."""

    def test_schema_version_is_13(self):
        self.assertEqual(SCHEMA_VERSION, 13)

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
        self.assertEqual(version, 13)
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


def _http_request(port, method, path, token=None, cookie=None, host=None, body=None):
    headers = {}
    if token is not None:
        headers["X-NUSM-Token"] = token
    if cookie is not None:
        headers["Cookie"] = cookie
    if host is not None:
        headers["Host"] = host
    payload = None
    if method == "POST":
        headers["Origin"] = f"http://127.0.0.1:{port}"
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body or {}).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = raw.decode("utf-8", errors="replace")
        return resp.status, parsed, raw
    finally:
        conn.close()


class AuthIsolationTest(TempHome):
    """Regression (1): /api/sessions and board APIs enforce auth and operator isolation."""

    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        svc = Service(self.store, flow.load())
        pid = svc.register_project("proj-fic", str(self.home / "proj-fic"))
        self.demand_id = svc.open_demand(pid, "Demanda Fictícia", "operator")
        self.token_a = "fictional-token-alice-0001"
        self.token_b = "fictional-token-bob-0002"
        self.digest_a = hashlib.sha256(self.token_a.encode()).hexdigest()
        self.digest_b = hashlib.sha256(self.token_b.encode()).hexdigest()
        self.srv_a, self.port_a, _ = board.make_server(
            port=board.free_port(), token=self.token_a, operator_id="alice")
        self.srv_b, self.port_b, _ = board.make_server(
            port=board.free_port(), token=self.token_b, operator_id="bob")
        threading.Thread(target=self.srv_a.serve_forever, daemon=True).start()
        threading.Thread(target=self.srv_b.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv_a.shutdown(); self.srv_a.server_close()
        self.srv_b.shutdown(); self.srv_b.server_close()
        self.store.close()
        super().tearDown()

    def test_sessions_401_without_token(self):
        code, _, _ = _http_request(self.port_a, "GET", "/api/sessions")
        self.assertEqual(code, 401)

    def test_sessions_401_with_cross_token_and_digest(self):
        for port, bad in ((self.port_b, self.token_a), (self.port_a, self.token_b),
                          (self.port_a, self.digest_a), (self.port_b, self.digest_b)):
            code, _, _ = _http_request(port, "GET", "/api/sessions", token=bad)
            self.assertEqual(code, 401, f"port {port} accepted foreign/digest credential")

    def test_sessions_403_wrong_host(self):
        code, _, _ = _http_request(self.port_a, "GET", "/api/sessions", token=self.token_a,
                                   host="evil.example:8765")
        self.assertEqual(code, 403)

    def test_sessions_200_with_own_header_and_cookie(self):
        for kwargs in ({"token": self.token_a}, {"cookie": f"nusm_board={self.token_a}"}):
            code, body, raw = _http_request(self.port_a, "GET", "/api/sessions", **kwargs)
            self.assertEqual(code, 200)
            self.assertIn("sessions", body)
            text = raw.decode("utf-8", errors="replace")
            for forbidden in (self.token_a, self.token_b, self.digest_a, self.digest_b):
                self.assertNotIn(forbidden, text)
            for session in body["sessions"]:
                self.assertNotIn("token", session)
                self.assertNotIn("digest", session)

    def test_digest_never_authenticates_http(self):
        for kwargs in ({"token": self.digest_a}, {"cookie": f"nusm_board={self.digest_a}"}):
            code, _, _ = _http_request(self.port_a, "GET", "/api/ping", **kwargs)
            self.assertEqual(code, 401)

    def test_own_cookie_and_header_200_on_ping(self):
        for kwargs in ({"token": self.token_a}, {"cookie": f"nusm_board={self.token_a}"}):
            code, body, _ = _http_request(self.port_a, "GET", "/api/ping", **kwargs)
            self.assertEqual(code, 200)
            self.assertTrue(body.get("ok"))

    def test_bad_host_403_on_api_ping(self):
        code, _, _ = _http_request(self.port_a, "GET", "/api/ping", token=self.token_a,
                                   host="attacker.local")
        self.assertEqual(code, 403)

    def test_cross_token_cannot_read_demand_or_decide(self):
        code, _, _ = _http_request(self.port_b, "GET", f"/api/demand/{self.demand_id}",
                                   token=self.token_a)
        self.assertEqual(code, 401)
        code, _, _ = _http_request(
            self.port_b, "POST", "/api/decide", token=self.token_a,
            body={"demand_id": self.demand_id, "gate": "prd", "verdict": "approved"})
        self.assertEqual(code, 401)
        count = self.store.conn.execute("SELECT count(*) FROM decisions WHERE demand_id=?",
                                        (self.demand_id,)).fetchone()[0]
        self.assertEqual(count, 0)

    def test_own_token_can_read_shared_demand(self):
        code, body, _ = _http_request(self.port_a, "GET", f"/api/demand/{self.demand_id}",
                                      token=self.token_a)
        self.assertEqual(code, 200)
        self.assertEqual(body["demand"]["id"], self.demand_id)
        # No state/token of the other operator is included in the demand detail.
        raw = json.dumps(body)
        self.assertNotIn(self.token_b, raw)
        self.assertNotIn(self.digest_b, raw)


class StateSecurityTest(TempHome):
    """Regression (2): private board state files from creation, on upgrade and on failure."""

    def setUp(self):
        super().setUp()
        self.dir = self.home / "state-sec"
        self.sf = self.dir / "board-alice.json"

    def test_state_file_is_private_from_creation(self):
        state = {"port": 1234, "token": "fictional-state-token-1", "pid": os.getpid(),
                 "operator_id": "alice"}
        board._publish_state(self.sf, state)
        self.assertEqual(json.loads(self.sf.read_text(encoding="utf-8"))["token"],
                         "fictional-state-token-1")
        self.assertTrue(board._state_file_secure(self.sf))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [self.sf.name])
        if os.name == "posix":
            self.assertEqual(self.dir.stat().st_mode & 0o777, 0o700)
            self.assertEqual(self.sf.stat().st_mode & 0o777, 0o600)
        else:
            self.assertTrue(board._windows_acl_restricted(self.dir))
            self.assertTrue(board._windows_acl_restricted(self.sf))

    def test_preexisting_permissive_dir_and_file_are_tightened(self):
        self.dir.mkdir(parents=True)
        self.sf.write_text(json.dumps({"port": 1, "token": "old-fictional-token",
                                       "pid": 1}), encoding="utf-8")
        if os.name == "posix":
            os.chmod(self.dir, 0o755)
            os.chmod(self.sf, 0o644)
        board._publish_state(self.sf, {"port": 2, "token": "new-fictional-token",
                                       "pid": 2, "operator_id": "alice"})
        text = self.sf.read_text(encoding="utf-8")
        self.assertIn("new-fictional-token", text)
        self.assertNotIn("old-fictional-token", text)
        self.assertTrue(board._state_file_secure(self.sf))
        if os.name == "posix":
            self.assertEqual(self.dir.stat().st_mode & 0o777, 0o700)
            self.assertEqual(self.sf.stat().st_mode & 0o777, 0o600)
        else:
            self.assertTrue(board._windows_acl_restricted(self.dir))
            self.assertTrue(board._windows_acl_restricted(self.sf))

    def test_protection_failure_writes_no_secret_and_keeps_old_state(self):
        board._ensure_private_dir(self.dir)
        secret = "fictional-secret-never-write"
        with mock.patch.object(board, "_restrict_private_file",
                               side_effect=OSError("simulated protection failure")):
            with self.assertRaises(OSError):
                board._publish_state(self.sf, {"port": 3, "token": secret, "pid": 3})
        self.assertFalse(self.sf.exists())
        for p in self.dir.rglob("*"):
            if p.is_file():
                self.assertNotIn(secret.encode(), p.read_bytes())
        board._publish_state(self.sf, {"port": 4, "token": "old-ok-token", "pid": 4})
        with mock.patch.object(board, "_restrict_private_file",
                               side_effect=OSError("simulated protection failure")):
            with self.assertRaises(OSError):
                board._publish_state(self.sf, {"port": 5, "token": secret, "pid": 5})
        text = self.sf.read_text(encoding="utf-8")
        self.assertIn("old-ok-token", text)
        self.assertNotIn(secret, text)

    def test_read_state_rejects_insecure_file(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.sf.write_text(json.dumps({"port": 9, "token": "fictional-insecure",
                                       "pid": 9}), encoding="utf-8")
        if os.name == "posix":
            os.chmod(self.sf, 0o644)
            self.assertFalse(board._state_file_secure(self.sf))
            with self.assertRaises(ValueError):
                board._read_state(self.sf)
        else:
            with mock.patch.object(board, "_state_file_secure", return_value=False):
                with self.assertRaises(ValueError):
                    board._read_state(self.sf)

    def test_ensure_does_not_reuse_insecure_state(self):
        sf = board.state_file("default")
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(json.dumps({"port": 1, "token": "fictional-old-token",
                                  "pid": 1}), encoding="utf-8")
        with mock.patch.object(board, "_state_file_secure", return_value=False), \
                mock.patch.object(board, "_alive", return_value=True), \
                mock.patch.object(board.subprocess, "Popen", side_effect=RuntimeError("no spawn")):
            with self.assertRaises(RuntimeError):
                board.ensure(operator_id="default", timeout=1.0)
        self.assertFalse(sf.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX umask/permission creation test")
    def test_permissive_umask_private_before_first_byte_and_after_replace(self):
        script = r'''
import json, os, sys
from pathlib import Path
os.umask(0)
sys.path.insert(0, sys.argv[2])
from nowuseeme import board
base = Path(sys.argv[1])

d1 = base / "new"
d1.mkdir()
sf1 = d1 / "board-alice.json"
seen = {}
orig_write = os.write
def spy(fd, data):
    if "mode" not in seen:
        seen["mode"] = os.fstat(fd).st_mode & 0o777
        seen["dir"] = d1.stat().st_mode & 0o777
    return orig_write(fd, data)
os.write = spy
board._publish_state(sf1, {"port": 1, "token": "fictional-umask-token-1", "pid": 1})
os.write = orig_write
seen["final_file"] = sf1.stat().st_mode & 0o777
seen["final_dir"] = d1.stat().st_mode & 0o777

d2 = base / "pre"
d2.mkdir()
sf2 = d2 / "board-alice.json"
sf2.write_text("{\"port\": 1, \"token\": \"fictional-old\"}", encoding="utf-8")
os.chmod(d2, 0o755)
os.chmod(sf2, 0o644)
seen2 = {}
def spy2(fd, data):
    if "mode" not in seen2:
        seen2["mode"] = os.fstat(fd).st_mode & 0o777
        seen2["dir"] = d2.stat().st_mode & 0o777
    return orig_write(fd, data)
os.write = spy2
board._publish_state(sf2, {"port": 2, "token": "fictional-umask-token-2", "pid": 2})
os.write = orig_write
seen2["final_file"] = sf2.stat().st_mode & 0o777
seen2["final_dir"] = d2.stat().st_mode & 0o777
seen2["has_new"] = "fictional-umask-token-2" in sf2.read_text(encoding="utf-8")
seen2["has_old"] = "fictional-old" in sf2.read_text(encoding="utf-8")
print(json.dumps({"new": seen, "pre": seen2}))
'''
        base = self.home / "umask-case"
        base.mkdir()
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        r = subprocess.run([sys.executable, "-c", script, str(base), str(SRC)],
                           capture_output=True, text=True, timeout=30, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        for key in ("new", "pre"):
            self.assertEqual(out[key]["mode"], 0o600, out)
            self.assertEqual(out[key]["dir"], 0o700, out)
            self.assertEqual(out[key]["final_file"], 0o600, out)
            self.assertEqual(out[key]["final_dir"], 0o700, out)
        self.assertTrue(out["pre"]["has_new"])
        self.assertFalse(out["pre"]["has_old"])

    @unittest.skipUnless(os.name == "nt", "Windows effective ACL test")
    def test_windows_effective_acl_restricted_to_user(self):
        board._publish_state(self.sf, {"port": 6, "token": "fictional-win-token", "pid": 6})
        user = (os.environ.get("USERNAME") or "").lower()
        for target in (self.dir, self.sf):
            r = board._icacls([str(target)])
            self.assertEqual(r.returncode, 0)
            text = r.stdout.decode("mbcs", errors="replace").replace(str(target), "")
            entry_lines = [ln for ln in text.splitlines() if ":(" in ln]
            self.assertTrue(entry_lines, text)
            for ln in entry_lines:
                principal = ln.split(":(", 1)[0].strip().lower()
                self.assertTrue(principal.rsplit("\\", 1)[-1] == user or principal in board._ACL_SYSTEM, ln)
            self.assertTrue(board._windows_acl_restricted(target))


class LegacyBoardTokenMigrationTest(TempHome):
    """Regression (3): mixed legacy DB fixture migrated transactionally, with backup/restore."""

    def _seed(self):
        store = Store(paths.db_path())
        with store.write() as c:
            c.execute("INSERT INTO projects(id,name,root,created_at) VALUES(?,?,?,?)",
                      ("prj_fic", "Projeto Fictício", "/tmp/proj-fic", 1700000000.0))
            c.execute("INSERT INTO demands(id,project_id,title,track,phase,status,created_at) "
                      "VALUES(?,?,?,?,?,?,?)",
                      ("dem_fic", "prj_fic", "Demanda Fictícia", "standard", "interview",
                       "open", 1700000001.0))
            c.execute("INSERT INTO messages(demand_id,author,kind,text,created_at) "
                      "VALUES(?,?,?,?,?)",
                      ("dem_fic", "operator", "operator", "mensagem fictícia", 1700000002.0))
            c.execute(
                "INSERT INTO board_sessions(session_id,operator_id,port,token,pid,started_at) "
                "VALUES(?,?,?,?,?,?)",
                ("brd_legacy_plain", "alice", 41001, "fictional-legacy-token-Alpha",
                 111, 1700000010.0))
            c.execute(
                "INSERT INTO board_sessions(session_id,operator_id,port,token,pid,started_at) "
                "VALUES(?,?,?,?,?,?)",
                ("brd_prior_digest", "bob", 41002,
                 hashlib.sha256(b"fictional-prior-token-Beta").hexdigest(),
                 222, 1700000011.0))
            c.execute(
                "INSERT INTO board_sessions(session_id,operator_id,port,token,pid,started_at) "
                "VALUES(?,?,?,?,?,?)",
                ("brd_ambiguous_hex", "carol", 41003, "a" * 64, 333, 1700000012.0))
        return store

    def _rows(self, store):
        return {r["session_id"]: dict(r) for r in store.conn.execute(
            "SELECT session_id, operator_id, port, token, pid, started_at FROM board_sessions")}

    def test_mixed_legacy_migration_preserves_digest_metadata_and_unrelated_rows(self):
        store = self._seed()
        before = self._rows(store)
        backups = self.home / "backups-mixed"
        self.assertTrue(board.migrate_board_tokens(store, backup_dir=backups))
        after = self._rows(store)
        expected = hashlib.sha256(b"fictional-legacy-token-Alpha").hexdigest()
        self.assertEqual(after["brd_legacy_plain"]["token"], expected)
        self.assertNotIn("fictional-legacy-token-Alpha",
                         json.dumps([r["token"] for r in after.values()]))
        self.assertEqual(after["brd_prior_digest"]["token"],
                         before["brd_prior_digest"]["token"])
        self.assertEqual(after["brd_ambiguous_hex"]["token"], "a" * 64)
        for sid, row in after.items():
            for field in ("operator_id", "port", "pid", "started_at"):
                self.assertEqual(row[field], before[sid][field])
        proj = store.conn.execute("SELECT name, root FROM projects WHERE id='prj_fic'").fetchone()
        self.assertEqual((proj["name"], proj["root"]), ("Projeto Fictício", "/tmp/proj-fic"))
        msg = store.conn.execute("SELECT text FROM messages WHERE demand_id='dem_fic'").fetchone()
        self.assertEqual(msg["text"], "mensagem fictícia")
        marker = store.conn.execute("SELECT value FROM meta WHERE key=?",
                                    (board.BOARD_TOKEN_MIGRATION_KEY,)).fetchone()
        self.assertEqual(marker["value"], str(board.BOARD_TOKEN_MIGRATION_VERSION))
        backup_files = sorted(backups.glob("*.db"))
        self.assertEqual(len(backup_files), 1)
        backup = backup_files[0]
        self.assertTrue(board._state_file_secure(backup)
                        or (os.name == "posix" and (backup.stat().st_mode & 0o777) == 0o600))
        if os.name == "nt":
            self.assertTrue(board._windows_acl_restricted(backup))
        else:
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertEqual(backups.stat().st_mode & 0o777, 0o700)
        ro = sqlite3.connect(f"file:{backup.as_posix()}?mode=ro", uri=True)
        try:
            old_token = ro.execute("SELECT token FROM board_sessions WHERE session_id=?",
                                   ("brd_legacy_plain",)).fetchone()[0]
        finally:
            ro.close()
        self.assertEqual(old_token, "fictional-legacy-token-Alpha")
        store.close()

    def test_second_open_is_idempotent(self):
        store = self._seed()
        backups = self.home / "backups-idem"
        self.assertTrue(board.migrate_board_tokens(store, backup_dir=backups))
        tokens = {sid: row["token"] for sid, row in self._rows(store).items()}
        backup_count = len(list(backups.glob("*.db")))
        store.close()
        reopened = Store(paths.db_path())
        self.assertFalse(board.migrate_board_tokens(reopened, backup_dir=backups))
        self.assertEqual({sid: row["token"] for sid, row in self._rows(reopened).items()}, tokens)
        self.assertEqual(len(list(backups.glob("*.db"))), backup_count)
        reopened.close()

    def test_transactional_rollback_on_failure(self):
        store = self._seed()
        with store.write() as c:
            c.execute(
                "INSERT INTO board_sessions(session_id,operator_id,port,token,pid,started_at) "
                "VALUES(?,?,?,?,?,?)",
                ("brd_legacy_plain_2", "dave", 41004, "fictional-legacy-token-Gamma",
                 444, 1700000013.0))
        backups = self.home / "backups-rollback"
        original = board._token_digest
        calls = {"n": 0}

        def flaky(tok):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated failure during migration")
            return original(tok)

        with mock.patch.object(board, "_token_digest", side_effect=flaky):
            with self.assertRaises(RuntimeError):
                board.migrate_board_tokens(store, backup_dir=backups)
        after = self._rows(store)
        self.assertEqual(after["brd_legacy_plain"]["token"], "fictional-legacy-token-Alpha")
        self.assertEqual(after["brd_legacy_plain_2"]["token"], "fictional-legacy-token-Gamma")
        marker = store.conn.execute("SELECT value FROM meta WHERE key=?",
                                    (board.BOARD_TOKEN_MIGRATION_KEY,)).fetchone()
        self.assertIsNone(marker)
        self.assertEqual(len(list(backups.glob("*.db"))), 1)
        self.assertTrue(board.migrate_board_tokens(store, backup_dir=backups))
        self.assertEqual(self._rows(store)["brd_legacy_plain_2"]["token"],
                         hashlib.sha256(b"fictional-legacy-token-Gamma").hexdigest())
        store.close()

    def test_backup_restore_and_reapply_on_temp_copy(self):
        store = self._seed()
        backups = self.home / "backups-restore"
        self.assertTrue(board.migrate_board_tokens(store, backup_dir=backups))
        store.close()
        backup = sorted(backups.glob("*.db"))[0]
        restore_path = self.home / "restored-copy.db"
        restore_path.write_bytes(backup.read_bytes())
        restored = Store(restore_path)
        row = restored.conn.execute(
            "SELECT token FROM board_sessions WHERE session_id='brd_legacy_plain'").fetchone()
        self.assertEqual(row["token"], "fictional-legacy-token-Alpha")
        self.assertEqual(restored.schema_version(), SCHEMA_VERSION)
        backups2 = self.home / "backups-reapply"
        self.assertTrue(board.migrate_board_tokens(restored, backup_dir=backups2))
        row = restored.conn.execute(
            "SELECT token FROM board_sessions WHERE session_id='brd_legacy_plain'").fetchone()
        digest = hashlib.sha256(b"fictional-legacy-token-Alpha").hexdigest()
        self.assertEqual(row["token"], digest)
        self.assertFalse(board.migrate_board_tokens(restored, backup_dir=backups2))
        row = restored.conn.execute(
            "SELECT token FROM board_sessions WHERE session_id='brd_legacy_plain'").fetchone()
        self.assertEqual(row["token"], digest)
        restored.close()

    def test_runtime_open_migrates_before_serving(self):
        store = self._seed()
        store.close()
        runtime = board._open_runtime_store()
        row = runtime.conn.execute(
            "SELECT token FROM board_sessions WHERE session_id='brd_legacy_plain'").fetchone()
        self.assertEqual(row["token"],
                         hashlib.sha256(b"fictional-legacy-token-Alpha").hexdigest())
        token_col = [r["token"] for r in runtime.conn.execute("SELECT token FROM board_sessions")]
        self.assertNotIn("fictional-legacy-token-Alpha", token_col)
        runtime.close()
        self.assertTrue(list(paths.backups_dir().glob("*.db")))
