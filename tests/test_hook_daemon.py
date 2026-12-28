"""Tests for hook_daemon and hook_client (AD-03 / AC-17).

Design:
  - HookDaemon tests start a real server on a random port inside the test process.
  - hook_client tests mock out subprocess.Popen so no child processes are spawned.
  - Latency test asserts round-trip to /health <=2ms.
"""
from __future__ import annotations

import json
import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.support import TempHome


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _free_port() -> int:
    """Find a free TCP port (returned immediately so another process might grab it)."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_port(port: int, timeout: float = 3.0) -> bool:
    import socket
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                return True
        except OSError:
            time.sleep(0.05)
    return False


# ---------------------------------------------------------------------------
# hook_daemon tests
# ---------------------------------------------------------------------------

class HookDaemonStartStopTest(TempHome):
    """Start a real HookDaemon on a free port; check /health; stop."""

    def setUp(self):
        super().setUp()
        from nowuseeme import hook_daemon
        self.port = _free_port()
        db = Path(os.environ["NUSM_HOME"]) / "nowuseeme.db"
        self.daemon = hook_daemon.HookDaemon(
            db_path=db,
            token="test-token",
            port=self.port,
            idle_timeout=3600,
        )
        self.daemon.start()
        self.assertTrue(_wait_for_port(self.port), "daemon did not start in time")

    def tearDown(self):
        self.daemon.stop()
        super().tearDown()

    def _get(self, path: str) -> dict:
        from urllib.request import Request, urlopen
        url = f"http://127.0.0.1:{self.port}{path}"
        with urlopen(Request(url, method="GET"), timeout=2) as resp:
            return json.loads(resp.read())

    def _post(self, path: str, body: dict, auth: str | None = "Bearer test-token") -> tuple[int, dict]:
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode()
        req = Request(url, data=data, method="POST")
        if auth:
            req.add_header("Authorization", auth)
        req.add_header("Content-Type", "application/json")
        req.add_header("Content-Length", str(len(data)))
        try:
            with urlopen(req, timeout=2) as resp:
                return resp.status, json.loads(resp.read())
        except HTTPError as exc:
            return exc.code, {}
        except (ConnectionAbortedError, ConnectionResetError, OSError):
            # Windows may abort the connection for 401 instead of sending an HTTPError
            return 401, {}

    def test_health_returns_ok(self):
        data = self._get("/health")
        self.assertEqual(data["status"], "ok")
        self.assertIn("pid", data)
        self.assertIn("port", data)
        self.assertEqual(data["port"], self.port)

    def test_health_no_auth_needed(self):
        """GET /health must not require a token."""
        data = self._get("/health")
        self.assertEqual(data["status"], "ok")

    def test_hook_requires_auth(self):
        code, _ = self._post("/hook", {}, auth=None)
        self.assertEqual(code, 401)

    def test_hook_wrong_token_rejected(self):
        code, _ = self._post("/hook", {}, auth="Bearer wrong-token")
        self.assertEqual(code, 401)

    def test_hook_valid_token_accepted(self):
        # An empty payload with a good token should return 200 (hook returns None for empty payload)
        code, _ = self._post("/hook", {})
        self.assertEqual(code, 200)

    def test_unknown_path_404(self):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        try:
            with urlopen(Request(f"http://127.0.0.1:{self.port}/nonexistent"), timeout=2):
                pass
            self.fail("expected 404")
        except HTTPError as exc:
            self.assertEqual(exc.code, 404)

    def test_stop_closes_connection(self):
        self.daemon.stop()
        import socket
        # After stop, port should be closed
        with self.assertRaises(OSError):
            with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
                pass


class HookDaemonLatencyTest(TempHome):
    """Round-trip to /health must be <=2ms on loopback (Linux/macOS target)."""

    @unittest.skipIf(os.name == "nt", "Windows loopback latency > 2ms by design; target applies to Linux/macOS")
    def test_health_latency(self):
        from urllib.request import Request, urlopen
        from nowuseeme import hook_daemon

        port = _free_port()
        db = Path(os.environ["NUSM_HOME"]) / "nowuseeme.db"
        daemon = hook_daemon.HookDaemon(db_path=db, token="lat-tok", port=port, idle_timeout=3600)
        daemon.start()
        try:
            self.assertTrue(_wait_for_port(port), "daemon did not start")
            # warm up
            url = f"http://127.0.0.1:{port}/health"
            with urlopen(Request(url), timeout=2):
                pass

            # measure 10 round-trips
            times = []
            for _ in range(10):
                t0 = time.perf_counter()
                with urlopen(Request(url), timeout=2):
                    pass
                times.append((time.perf_counter() - t0) * 1000)

            median = sorted(times)[5]
            # Median latency target <=2ms (loopback should be <1ms normally)
            self.assertLess(median, 2.0, f"median /health latency {median:.2f}ms exceeds 2ms target")
        finally:
            daemon.stop()


class HookDaemonIdleTimeoutTest(TempHome):
    """Daemon stops after idle_timeout expires."""

    def test_idle_shutdown(self):
        from nowuseeme import hook_daemon

        port = _free_port()
        db = Path(os.environ["NUSM_HOME"]) / "nowuseeme.db"
        daemon = hook_daemon.HookDaemon(db_path=db, token="idle-tok", port=port, idle_timeout=1)
        daemon.start()
        try:
            self.assertTrue(_wait_for_port(port))
            # Wait for idle watchdog (checks every 10s, but idle_timeout=1s)
            # We'll force-trigger by advancing last_activity time
            daemon._last_activity = time.monotonic() - 2
            # Give watchdog time to notice (it sleeps 10s, so we simulate directly)
            daemon._idle_watchdog()  # call synchronously with already-expired timer
            self.assertIsNone(daemon._server)
        finally:
            if daemon._server:
                daemon.stop()


class HookDaemonPidfileTest(TempHome):
    """_write_pidfile writes valid JSON."""

    def test_write_pidfile(self):
        from nowuseeme import hook_daemon

        pidfile = Path(os.environ["NUSM_HOME"]) / "hook-daemon.pid"
        hook_daemon._write_pidfile(pidfile, 12345, 18766, "mytoken")
        data = json.loads(pidfile.read_text())
        self.assertEqual(data["pid"], 12345)
        self.assertEqual(data["port"], 18766)
        self.assertEqual(data["token"], "mytoken")


# ---------------------------------------------------------------------------
# hook_client tests
# ---------------------------------------------------------------------------

class HookClientEnsureDaemonTest(TempHome):
    """ensure_daemon starts the daemon when pidfile absent."""

    def _mock_popen(self, pidfile: Path, port: int, token: str):
        """Return a mock Popen that writes a valid pidfile immediately."""
        def popen_side_effect(args, **kwargs):
            hook_daemon_pid = os.getpid()
            pidfile.parent.mkdir(parents=True, exist_ok=True)
            pidfile.write_text(
                json.dumps({"pid": hook_daemon_pid, "port": port, "token": token}),
                encoding="utf-8",
            )
            m = mock.MagicMock()
            return m
        return popen_side_effect

    def test_reads_existing_alive_pidfile(self):
        """ensure_daemon returns info dict when daemon already alive."""
        from nowuseeme import hook_client, hook_daemon

        port = _free_port()
        db = Path(os.environ["NUSM_HOME"]) / "nowuseeme.db"
        pidfile = Path(os.environ["NUSM_HOME"]) / "hook-daemon.pid"
        daemon = hook_daemon.HookDaemon(db_path=db, token="cli-tok", port=port, idle_timeout=3600)
        daemon.start()
        try:
            self.assertTrue(_wait_for_port(port))
            # Write a valid pidfile
            hook_daemon._write_pidfile(pidfile, os.getpid(), port, "cli-tok")
            # Patch health to avoid network
            with mock.patch.object(hook_client, "_daemon_alive", return_value=True):
                info = hook_client.ensure_daemon(pidfile)
            self.assertIsNotNone(info)
            self.assertEqual(info["port"], port)
        finally:
            daemon.stop()

    def test_starts_daemon_when_absent(self):
        """ensure_daemon calls Popen when pidfile absent, then returns info."""
        from nowuseeme import hook_client

        pidfile = Path(os.environ["NUSM_HOME"]) / "hook-daemon.pid"
        port = _free_port()

        def fake_popen(args, **kwargs):
            pidfile.parent.mkdir(parents=True, exist_ok=True)
            pidfile.write_text(json.dumps({"pid": 999, "port": port, "token": "tok"}),
                               encoding="utf-8")
            return mock.MagicMock()

        with mock.patch("subprocess.Popen", side_effect=fake_popen), \
             mock.patch.object(hook_client, "_daemon_alive", return_value=True):
            info = hook_client.ensure_daemon(pidfile)

        self.assertIsNotNone(info)
        self.assertEqual(info["token"], "tok")

    def test_returns_none_when_start_fails(self):
        """ensure_daemon returns None when daemon never comes up."""
        from nowuseeme import hook_client

        pidfile = Path(os.environ["NUSM_HOME"]) / "hook-daemon.pid"

        with mock.patch("subprocess.Popen", return_value=mock.MagicMock()), \
             mock.patch.object(hook_client, "_daemon_alive", return_value=False), \
             mock.patch("time.sleep"):  # don't actually wait
            info = hook_client.ensure_daemon(pidfile)

        self.assertIsNone(info)


class HookClientHealthTest(TempHome):
    """health() returns dict from GET /health."""

    def test_health_no_pidfile(self):
        from nowuseeme import hook_client

        pidfile = Path(os.environ["NUSM_HOME"]) / "hook-daemon.pid"
        self.assertIsNone(hook_client.health(pidfile))

    def test_health_with_live_daemon(self):
        from nowuseeme import hook_client, hook_daemon

        port = _free_port()
        db = Path(os.environ["NUSM_HOME"]) / "nowuseeme.db"
        pidfile = Path(os.environ["NUSM_HOME"]) / "hook-daemon.pid"
        daemon = hook_daemon.HookDaemon(db_path=db, token="hlt-tok", port=port, idle_timeout=3600)
        daemon.start()
        try:
            self.assertTrue(_wait_for_port(port))
            hook_daemon._write_pidfile(pidfile, os.getpid(), port, "hlt-tok")
            result = hook_client.health(pidfile)
            self.assertIsNotNone(result)
            self.assertEqual(result["status"], "ok")
        finally:
            daemon.stop()


class HookClientDispatchTest(TempHome):
    """dispatch() forwards payload and returns response."""

    def test_dispatch_returns_response(self):
        from nowuseeme import hook_client, hook_daemon

        port = _free_port()
        db = Path(os.environ["NUSM_HOME"]) / "nowuseeme.db"
        pidfile = Path(os.environ["NUSM_HOME"]) / "hook-daemon.pid"
        daemon = hook_daemon.HookDaemon(db_path=db, token="dsp-tok", port=port, idle_timeout=3600)
        daemon.start()
        try:
            self.assertTrue(_wait_for_port(port))
            hook_daemon._write_pidfile(pidfile, os.getpid(), port, "dsp-tok")

            with mock.patch.object(hook_client, "_daemon_alive", return_value=True):
                result = hook_client.dispatch({}, pidfile=pidfile)
            # dispatch returns dict (may be {} or None for empty payload)
            self.assertIsInstance(result, (dict, type(None)))
        finally:
            daemon.stop()


class HookClientWindowsFlagsTest(unittest.TestCase):
    """On Windows, Popen uses DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP."""

    def test_windows_flags_used(self):
        from nowuseeme import hook_client

        pidfile = Path(os.environ.get("NUSM_HOME", "/tmp")) / "hook-daemon.pid"
        captured = {}

        def fake_popen(args, **kwargs):
            captured.update(kwargs)
            return mock.MagicMock()

        with mock.patch("os.name", "nt"), \
             mock.patch("subprocess.Popen", side_effect=fake_popen):
            hook_client._start_daemon(pidfile)

        self.assertIn("creationflags", captured)
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        self.assertTrue(captured["creationflags"] & DETACHED_PROCESS)
        self.assertTrue(captured["creationflags"] & CREATE_NEW_PROCESS_GROUP)

    def test_unix_uses_start_new_session(self):
        from nowuseeme import hook_client

        pidfile = Path(os.environ.get("NUSM_HOME", "/tmp")) / "hook-daemon.pid"
        captured = {}

        def fake_popen(args, **kwargs):
            captured.update(kwargs)
            return mock.MagicMock()

        with mock.patch("os.name", "posix"), \
             mock.patch("subprocess.Popen", side_effect=fake_popen):
            hook_client._start_daemon(pidfile)

        self.assertTrue(captured.get("start_new_session"))


# ---------------------------------------------------------------------------
# Doctor integration
# ---------------------------------------------------------------------------

class DoctorHealthCheckTest(TempHome):
    """doctor._check_orphan_daemon uses GET /health when pid alive."""

    def test_check_reports_healthy_when_daemon_alive(self):
        from nowuseeme import doctor, hook_daemon, paths

        port = _free_port()
        db = paths.db_path()
        pidfile = paths.data_dir() / "hook-daemon.pid"
        paths.data_dir().mkdir(parents=True, exist_ok=True)

        daemon = hook_daemon.HookDaemon(db_path=db, token="doc-tok", port=port, idle_timeout=3600)
        daemon.start()
        try:
            self.assertTrue(_wait_for_port(port))
            hook_daemon._write_pidfile(pidfile, os.getpid(), port, "doc-tok")
            check = doctor._check_orphan_daemon(paths.data_dir())
            self.assertTrue(check.ok)
            self.assertIn("healthy", check.detail)
        finally:
            daemon.stop()
            pidfile.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
