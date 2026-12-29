"""`now-u-see-me doctor`: plain-language health checks."""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import paths


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fixable: bool = False
    fix_detail: str = field(default="", compare=False)


def _probe_data_dir(d: Path):
    """Return (ok, detail, fixable). Does NOT create the directory."""
    if not d.exists():
        return False, f"data folder does not exist: {d}", True
    try:
        probe = d / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True, f"data folder is writable: {d}", False
    except OSError as exc:
        return False, f"cannot write to {d}: {exc}", False


def _check_orphan_daemon(d: Path) -> Check:
    """Detect a stale hook-daemon pidfile (process dead but file exists)."""
    pidfile = d / "hook-daemon.pid"
    if not pidfile.exists():
        return Check("orphan_daemon", True, "no hook-daemon pidfile (daemon not started yet)")
    try:
        import json as _json
        info = _json.loads(pidfile.read_text(encoding="utf-8"))
        pid = int(info.get("pid", 0))
    except Exception as exc:  # noqa: BLE001
        return Check("orphan_daemon", False,
                     f"hook-daemon pidfile unreadable: {exc}; run --fix to remove it", fixable=True)
    alive = _pid_alive(pid)
    if alive:
        # Also validate via HTTP /health for a stronger liveness check
        try:
            from . import hook_client
            h = hook_client.health(pidfile)
            if h and h.get("status") == "ok":
                return Check("orphan_daemon", True, f"hook-daemon running and healthy (pid={pid})")
        except Exception:  # noqa: BLE001
            pass
        return Check("orphan_daemon", True, f"hook-daemon running (pid={pid})")
    return Check("orphan_daemon", False,
                 f"stale hook-daemon pidfile (pid={pid} is not running); run --fix to remove it",
                 fixable=True)


def _gh_merged(stdout: str) -> bool | None:
    """Parse ``gh pr view --json state,mergedAt``. None when unparseable."""
    import json as _json
    try:
        data = _json.loads(stdout or "")
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or "state" not in data:
        return None
    return str(data.get("state", "")).upper() == "MERGED" or bool(data.get("mergedAt"))


_SAFE_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")


def _branch_merged(root: str, branch: str, runner, which) -> bool:
    """True when the demand branch has a merged MR (gh) or is already an ancestor of main/master (git).
    FINDING-L42: the branch name comes from the database, so anything that could be read as an option
    (leading '-') or is not a plain ref name is refused before reaching gh/git."""
    if not _SAFE_BRANCH.match(branch or "") or ".." in branch:
        return False
    if which("gh"):
        try:
            p = runner(["gh", "pr", "view", branch, "--json", "state,mergedAt"],
                       capture_output=True, text=True, timeout=15, cwd=str(root))
            if getattr(p, "returncode", 1) == 0:
                parsed = _gh_merged(getattr(p, "stdout", ""))
                if parsed is not None:
                    return parsed
        except Exception:  # noqa: BLE001
            pass
    for base in ("main", "master"):
        if branch == base:
            continue
        try:
            p = runner(["git", "-C", str(root), "merge-base", "--is-ancestor", f"refs/heads/{branch}",
                        f"refs/heads/{base}"],
                       capture_output=True, text=True, timeout=15)
            if getattr(p, "returncode", 1) == 0:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _check_stuck_merged(d: Path, runner=None, which=None) -> Check:
    """#82: detect an open demand whose branch was already merged while cards are still unfinished."""
    import subprocess
    runner = runner or subprocess.run
    which = which or shutil.which
    db = paths.db_path()
    if not db.exists():
        return Check("stuck_merged", True, "no database yet")
    try:
        # FINDING-L43: read-only, and the connection is always closed.
        with contextlib.closing(sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)) as con:
            con.row_factory = sqlite3.Row
            rows = con.execute(
                "SELECT d.id AS demand_id, d.branch, p.root, "
                "(SELECT count(*) FROM cards c WHERE c.demand_id=d.id AND c.level!='epic' "
                " AND c.column_name!='done') AS open_cards "
                "FROM demands d JOIN projects p ON p.id=d.project_id WHERE d.status='open'"
            ).fetchall()
    except sqlite3.Error as exc:
        return Check("stuck_merged", True, f"could not inspect demands for merged MRs: {exc}")
    stuck = []
    for row in rows:
        if not row["open_cards"] or not row["branch"]:
            continue
        if _branch_merged(row["root"], row["branch"], runner, which):
            stuck.append(f"demand {row['demand_id']} branch {row['branch']} already merged "
                         f"with {row['open_cards']} card(s) not done")
    if stuck:
        return Check("stuck_merged", False, "; ".join(stuck))
    return Check("stuck_merged", True, "no open demand with a merged branch and unfinished cards")


def _pid_alive(pid: int) -> bool:
    """Whether a process exists. Never signals it: on Windows ``os.kill(pid, 0)`` would send CTRL_C_EVENT,
    so the process is opened read-only instead. FINDING-M4: EPERM means it exists but belongs to someone else."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() == 5  # ERROR_ACCESS_DENIED: exists, not ours
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (OSError, ProcessLookupError):
        return False


def run(which=shutil.which, runner=None) -> list:
    checks = []
    v = sys.version_info
    checks.append(Check("python", v >= (3, 10), f"Python {v.major}.{v.minor} (needs 3.10 or newer)"))
    checks.append(Check("git", bool(which("git")), "git found" if which("git") else "git is not on PATH; install git"))
    d = paths.data_dir()
    ok, detail, fixable = _probe_data_dir(d)
    if not ok and not d.exists():
        # attempt non-destructive mkdir so the rest of the checks can proceed
        try:
            d.mkdir(parents=True, exist_ok=True)
            ok, detail, fixable = _probe_data_dir(d)
        except OSError:
            pass
    checks.append(Check("data_dir", ok, detail, fixable=fixable))
    synced = paths.is_synced_folder(d)
    checks.append(Check("not_synced", not synced,
                        "data folder is not inside a sync client" if not synced else
                        f"{d} looks like a synced folder (OneDrive/Dropbox/iCloud/Google Drive); SQLite can get "
                        "corrupted there. Set NUSM_HOME to a local folder."))
    db = paths.db_path()
    if db.exists():
        try:
            con = sqlite3.connect(str(db))
            ok = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            con.close()
            checks.append(Check("database", ok, "database integrity ok" if ok else "database integrity check failed"))
        except sqlite3.Error as exc:
            checks.append(Check("database", False, f"cannot open database: {exc}"))
    else:
        checks.append(Check("database", True, "no database yet (created on first use)"))
    checks.append(_check_orphan_daemon(d))
    checks.append(_check_stuck_merged(d, runner=runner, which=which))
    hermes = which("hermes")
    checks.append(Check("runtime_hermes", True, "Hermes found" if hermes else
                        "Hermes not found (only needed for the Hermes adapter)"))
    if hermes and os.environ.get("NUSM_DOCTOR_RUNTIME", "1") != "0":
        checks.extend(hermes_checks())
    return checks


def hermes_checks(runner=None) -> list:
    """Is the Hermes adapter installed the way the entry skill expects?"""
    import subprocess

    from . import profiles
    from .adapters import hermes as h
    runner = runner or subprocess.run
    out = []
    try:
        root = h.hermes_root(runner)
        listed = h._profiles(runner)
    except (OSError, IndexError) as exc:
        return [Check("hermes_install", False, f"cannot query Hermes: {exc}")]
    missing = [profiles.profile_name(a) for a in profiles.AGENTS if not h._has_profile(listed, profiles.profile_name(a))]
    out.append(Check("agent_profiles", not missing, "nine agent profiles present (nusm-*)" if not missing else
                     f"missing agent profiles: {', '.join(missing)}; run `now-u-see-me install hermes`", True))
    skill = root / "skills" / "now-u-see-me" / "SKILL.md"
    ok = skill.exists() and "{{NUSM}}" not in skill.read_text(encoding="utf-8")
    out.append(Check("entry_skill", ok, "/now-u-see-me skill installed in the default profile" if ok else
                     "the /now-u-see-me skill is missing; run `now-u-see-me install hermes`", True))
    mcp = runner(["hermes", "-p", h.HOST_PROFILE, "mcp", "list"], **h._KW).stdout or ""
    ok = re.search(r"^\s*nusm\s", mcp, re.M) is not None
    out.append(Check("mcp_default", ok, "MCP server `nusm` registered in the default profile" if ok else
                     "MCP server `nusm` missing in the default profile; run `now-u-see-me install hermes`", True))
    stale = [p for p in h.LEGACY_PROFILES if h._has_profile(listed, p)]
    out.append(Check("no_legacy", not stale, "no legacy profiles" if not stale else
                     f"legacy profiles still present: {', '.join(stale)}", True))
    out.append(Check("launcher", h.launcher_path().exists(), f"launcher at {h.launcher_path()}"))
    return out


def fix(checks: list, runner=None) -> list[str]:
    """Attempt safe, non-destructive fixes for failed fixable checks.

    Returns a list of human-readable result lines (one per attempted fix).
    Does NOT re-run the checks; call run() again after this if you need updated state.
    """
    import subprocess
    runner = runner or subprocess.run

    results = []
    d = paths.data_dir()

    for c in checks:
        if c.ok or not c.fixable:
            continue
        if c.name == "data_dir":
            try:
                d.mkdir(parents=True, exist_ok=True)
                results.append(f"fixed data_dir: created {d}")
            except OSError as exc:
                results.append(f"could not fix data_dir: {exc}")

        elif c.name == "orphan_daemon":
            pidfile = d / "hook-daemon.pid"
            try:
                pidfile.unlink(missing_ok=True)
                results.append("fixed orphan_daemon: removed stale hook-daemon.pid")
            except OSError as exc:
                results.append(f"could not fix orphan_daemon: {exc}")

        elif c.name == "no_legacy":
            # Remove legacy Hermes profiles listed in LEGACY_PROFILES
            try:
                from .adapters import hermes as h
                listed = h._profiles(runner)
                stale = [p for p in h.LEGACY_PROFILES if h._has_profile(listed, p)]
                for legacy in stale:
                    try:
                        runner(["hermes", "profile", "delete", legacy, "-y"], input="y\n", **h._KW)
                        results.append(f"fixed legacy_profiles: removed {legacy}")
                    except OSError as exc:
                        results.append(f"could not remove legacy profile {legacy}: {exc}")
            except Exception as exc:  # noqa: BLE001
                results.append(f"could not fix legacy_profiles: {exc}")

    return results


def render(checks: list) -> str:
    return "\n".join(("OK   " if c.ok else "FAIL ") + f"{c.name}: {c.detail}" for c in checks)
