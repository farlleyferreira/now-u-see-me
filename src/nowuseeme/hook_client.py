"""hook_client: auto-starts and communicates with the hook daemon at localhost:18766.

Cross-platform:
  - Unix/macOS: Popen(start_new_session=True)
  - Windows:    Popen(creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

PORT = 18766
_START_TIMEOUT = 5.0   # seconds to wait for daemon to come up
_HTTP_TIMEOUT = 2.0    # seconds for each HTTP request (latency target ≤2ms loopback)


# ---------------------------------------------------------------------------
# pidfile helpers
# ---------------------------------------------------------------------------

def _read_pidfile(pidfile: Path) -> dict | None:
    try:
        return json.loads(pidfile.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------
# health check
# ---------------------------------------------------------------------------

def health(pidfile: Path | None = None) -> dict | None:
    """GET /health from the running daemon; return response dict or None."""
    from . import paths
    if pidfile is None:
        pidfile = paths.data_dir() / "hook-daemon.pid"
    info = _read_pidfile(pidfile)
    if not info:
        return None
    try:
        url = f"http://127.0.0.1:{info['port']}/health"
        with urlopen(Request(url, method="GET"), timeout=_HTTP_TIMEOUT) as resp:
            return json.loads(resp.read())
    except Exception:  # noqa: BLE001
        return None


def _daemon_alive(info: dict) -> bool:
    """Return True if the daemon at info['port'] responds to GET /health."""
    try:
        url = f"http://127.0.0.1:{info['port']}/health"
        with urlopen(Request(url, method="GET"), timeout=_HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read())
            return data.get("status") == "ok"
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# daemon launch
# ---------------------------------------------------------------------------

def _start_daemon(pidfile: Path) -> None:
    """Launch hook_daemon as a detached background process."""
    args = [sys.executable, "-m", "nowuseeme.hook_daemon"]
    env = os.environ.copy()
    env["NUSM_HOME"] = str(pidfile.parent)

    kwargs: dict = dict(
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    if os.name == "nt":
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        kwargs["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    subprocess.Popen(args, **kwargs)  # noqa: S603


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def ensure_daemon(pidfile: Path | None = None) -> dict | None:
    """Ensure the daemon is running; return info dict or None on failure."""
    from . import paths
    if pidfile is None:
        pidfile = paths.data_dir() / "hook-daemon.pid"

    info = _read_pidfile(pidfile)
    if info and _daemon_alive(info):
        return info

    # Start a new daemon instance
    _start_daemon(pidfile)

    deadline = time.monotonic() + _START_TIMEOUT
    while time.monotonic() < deadline:
        time.sleep(0.05)
        info = _read_pidfile(pidfile)
        if info and _daemon_alive(info):
            return info
    return None


def dispatch(payload: dict, pidfile: Path | None = None) -> dict | None:
    """Send a hook payload to the daemon (auto-start if needed); return response or None."""
    info = ensure_daemon(pidfile)
    if info is None:
        return None
    try:
        url = f"http://127.0.0.1:{info['port']}/hook"
        body = json.dumps(payload, ensure_ascii=False).encode()
        req = Request(url, data=body, method="POST")
        req.add_header("Authorization", f"Bearer {info['token']}")
        req.add_header("Content-Type", "application/json")
        req.add_header("Content-Length", str(len(body)))
        with urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
            data = resp.read()
            return json.loads(data) if data else None
    except Exception:  # noqa: BLE001
        return None


def restart(pidfile: Path | None = None) -> dict | None:
    """Stop any running daemon (via pidfile) and start a new one."""
    from . import paths
    if pidfile is None:
        pidfile = paths.data_dir() / "hook-daemon.pid"

    # kill existing if alive
    info = _read_pidfile(pidfile)
    if info:
        _kill_pid(info.get("pid", 0))
        try:
            pidfile.unlink(missing_ok=True)
        except OSError:
            pass

    return ensure_daemon(pidfile)


def _kill_pid(pid: int) -> None:
    if pid <= 0:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],  # noqa: S603 S607
                           capture_output=True, timeout=5)
        else:
            import signal
            os.kill(pid, signal.SIGTERM)
    except Exception:  # noqa: BLE001
        pass
