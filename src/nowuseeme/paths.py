"""Where Now U See Me keeps its data (outside the installed package)."""
from __future__ import annotations

import os
import re
from pathlib import Path

_SYNCED = re.compile(r"(OneDrive|Dropbox|iCloudDrive|iCloud Drive|Google Drive|Mobile Documents)", re.IGNORECASE)


def _is_windows() -> bool:
    return os.name == "nt"


def data_dir() -> Path:
    override = os.environ.get("NUSM_HOME")
    if override:
        return Path(override)
    if _is_windows():
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "nowuseeme"
    return Path.home() / ".nowuseeme"


def db_path() -> Path:
    return data_dir() / "nowuseeme.db"


def journal_dir() -> Path:
    return data_dir() / "journal"


def quarantine_dir() -> Path:
    return journal_dir() / "quarantine"


def backups_dir() -> Path:
    return data_dir() / "backups"


def is_synced_folder(p: Path) -> bool:
    """Heuristic: SQLite files inside sync clients get corrupted while in use."""
    return bool(_SYNCED.search(str(p)))
