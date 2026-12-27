"""`now-u-see-me doctor`: plain-language health checks."""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from . import paths


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fixable: bool = False


def run(which=shutil.which) -> list:
    checks = []
    v = sys.version_info
    checks.append(Check("python", v >= (3, 10), f"Python {v.major}.{v.minor} (needs 3.10 or newer)"))
    checks.append(Check("git", bool(which("git")), "git found" if which("git") else "git is not on PATH; install git"))
    d = paths.data_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks.append(Check("data_dir", True, f"data folder is writable: {d}"))
    except OSError as exc:
        checks.append(Check("data_dir", False, f"cannot write to {d}: {exc}"))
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


def render(checks: list) -> str:
    return "\n".join(("OK   " if c.ok else "FAIL ") + f"{c.name}: {c.detail}" for c in checks)
