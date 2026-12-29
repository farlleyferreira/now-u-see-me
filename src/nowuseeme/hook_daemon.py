"""Hook daemon: persistent HTTP server at localhost:18766.

Receives hook payloads via POST /hook, processes them via hook.handle(),
and returns the result.  The daemon writes pid+port+token to a pidfile
so hook_client can discover and authenticate it.

stdlib only: http.server + threading.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PORT = 18766
IDLE_TIMEOUT = 1800  # 30 minutes in seconds
MAX_BODY = 1024 * 1024  # 1 MiB: hook payloads are small JSON documents


# ---------------------------------------------------------------------------
# Persistent SQLite store wrapper (check_same_thread=False)
# ---------------------------------------------------------------------------

class _DaemonStore:
    """Thin wrapper holding a persistent WAL connection for the daemon."""

    def __init__(self, path: Path) -> None:
        from .store import Store  # import for migrate() reuse
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(
            str(self.path),
            isolation_level=None,
            timeout=30,
            check_same_thread=False,
        )
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=30000")
        # run migrations via Store (we share its migrate() method)
        _tmp = Store.__new__(Store)
        _tmp.path = self.path
        _tmp.conn = self.conn
        _tmp.migrate(None)

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

class _Handler(BaseHTTPRequestHandler):
    """Minimal HTTP handler; daemon reference injected as server.daemon."""

    def log_message(self, format, *args):  # noqa: A002  # silence default access log
        pass

    def _send_json(self, code: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self) -> bool:
        auth = self.headers.get("Authorization", "")
        expected = f"Bearer {self.server.daemon.token}"  # type: ignore[attr-defined]
        return hmac.compare_digest(auth, expected)

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            daemon = self.server.daemon  # type: ignore[attr-defined]
            daemon._touch()
            self._send_json(200, {
                "status": "ok",
                "pid": os.getpid(),
                "port": daemon.port,
                "uptime_s": int(time.monotonic() - daemon._start_time),
            })
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        if self.path != "/hook":
            self._send_json(404, {"error": "not found"})
            return
        if not self._auth():
            self._send_json(401, {"error": "unauthorized"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            self._send_json(400, {"error": "bad request"})
            return
        if length < 0 or length > MAX_BODY:  # FINDING-M12: bounded body after auth
            self._send_json(413, {"error": "payload too large"})
            return
        try:
            body = self.rfile.read(length)
            payload = json.loads(body or b"{}")
        except (ValueError, OSError):
            self._send_json(400, {"error": "bad request"})
            return
        daemon = self.server.daemon  # type: ignore[attr-defined]
        daemon._touch()
        result = daemon._handle(payload)
        self._send_json(200, result if result is not None else {})


# ---------------------------------------------------------------------------
# Daemon class
# ---------------------------------------------------------------------------

class HookDaemon:
    def __init__(
        self,
        db_path: Path,
        token: str,
        host: str = "127.0.0.1",
        port: int = PORT,
        idle_timeout: int = IDLE_TIMEOUT,
    ) -> None:
        self.db_path = Path(db_path)
        self.token = token
        self.host = host
        self.port = port
        self.idle_timeout = idle_timeout
        self._start_time = time.monotonic()
        self._last_activity = time.monotonic()
        self._store: _DaemonStore | None = None
        self._server: HTTPServer | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # activity tracking

    def _touch(self) -> None:
        self._last_activity = time.monotonic()

    # ------------------------------------------------------------------
    # persistent connection

    def _get_store(self) -> _DaemonStore:
        with self._lock:
            if self._store is None:
                self._store = _DaemonStore(self.db_path)
            return self._store

    # ------------------------------------------------------------------
    # hook dispatch

    def _handle(self, payload: dict) -> dict | None:
        try:
            from . import flow, hook
            from .service import Service
            store = self._get_store()
            svc = Service(store, flow.load())  # type: ignore[arg-type]
            return hook.handle(payload, svc)
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    # ------------------------------------------------------------------
    # lifecycle

    def start(self) -> None:
        self._server = HTTPServer((self.host, self.port), _Handler)
        self._server.daemon = self  # type: ignore[attr-defined]
        t = threading.Thread(
            target=self._server.serve_forever,
            name="hook-daemon-http",
            daemon=True,
        )
        t.start()
        wt = threading.Thread(
            target=self._idle_watchdog,
            name="hook-daemon-idle",
            daemon=True,
        )
        wt.start()

    def stop(self) -> None:
        if self._server:
            srv = self._server
            self._server = None
            try:
                srv.shutdown()
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            if self._store:
                self._store.close()
                self._store = None

    def _idle_watchdog(self) -> None:
        while self._server is not None:
            time.sleep(10)
            if time.monotonic() - self._last_activity > self.idle_timeout:
                self.stop()
                return


# ---------------------------------------------------------------------------
# Entry point helpers
# ---------------------------------------------------------------------------

def _write_pidfile(pidfile: Path, pid: int, port: int, token: str) -> None:
    # Create parent directory with mode 0o700 (owner-only) to protect the token.
    pidfile.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = json.dumps({"pid": pid, "port": port, "token": token}).encode()
    # Write with mode 0o600 (owner read/write only) so the token is not world-readable.
    fd = os.open(str(pidfile), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def run(
    db_path: Path,
    pidfile: Path,
    port: int = PORT,
    idle_timeout: int = IDLE_TIMEOUT,
) -> None:
    """Start the daemon and block until it exits (idle timeout or signal)."""
    token = secrets.token_hex(32)
    _write_pidfile(pidfile, os.getpid(), port, token)
    daemon = HookDaemon(db_path=db_path, token=token, port=port, idle_timeout=idle_timeout)
    try:
        daemon.start()
        try:
            while daemon._server is not None:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    finally:
        daemon.stop()
        try:
            pidfile.unlink(missing_ok=True)
        except OSError:
            pass


if __name__ == "__main__":
    import argparse

    from . import paths

    p = argparse.ArgumentParser(description="Now U See Me hook daemon")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--idle-timeout", type=int, default=IDLE_TIMEOUT, dest="idle_timeout")
    args = p.parse_args()
    run(paths.db_path(), paths.data_dir() / "hook-daemon.pid", args.port, args.idle_timeout)
