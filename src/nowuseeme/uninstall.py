"""`now-u-see-me uninstall`: removes the program and the database; backups are kept."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from . import paths


def _package_command() -> list:
    prefix = sys.prefix.replace("\\", "/").lower()
    if "/uv/" in prefix and "/tools/" in prefix:
        return ["uv", "tool", "uninstall", "now-u-see-me"]
    return [sys.executable, "-m", "pip", "uninstall", "-y", "now-u-see-me"]


def plan() -> dict:
    db = paths.db_path()
    size = sum(p.stat().st_size for p in (db, Path(str(db) + "-wal"), Path(str(db) + "-shm")) if p.exists())
    return {"database": str(db), "database_bytes": size, "journal": str(paths.journal_dir()),
            "backups_kept": str(paths.backups_dir()), "package_command": _package_command()}


def run(yes: bool, runner=subprocess.run) -> dict:
    info = plan()
    if not yes:
        info["done"] = False
        return info
    try:
        from . import board
        board.stop()
        from .adapters import hermes
        info["hermes"] = hermes.uninstall(runner=runner)
    except Exception as exc:  # noqa: BLE001 - removing the data must not depend on the runtime being present
        info["hermes"] = [f"hermes cleanup skipped: {exc}"]
    db = paths.db_path()
    for p in (db, Path(str(db) + "-wal"), Path(str(db) + "-shm")):
        p.unlink(missing_ok=True)
    shutil.rmtree(paths.journal_dir(), ignore_errors=True)
    r = runner(info["package_command"])
    info["package_removed"] = getattr(r, "returncode", 1) == 0
    info["done"] = True
    return info
