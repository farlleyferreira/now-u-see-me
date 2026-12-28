"""Wiring shared by the CLI, the MCP server and the hook."""
from __future__ import annotations

import json
import os

from . import flow, journal, paths
from .service import Service
from .store import Store


def load_config() -> dict:
    p = paths.data_dir() / "config.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


def proxy_mode() -> bool:
    if os.environ.get("NUSM_PROXY") in ("1", "true", "yes"):
        return True
    return bool(load_config().get("proxy_mode"))


def open_service() -> Service:
    store = Store(paths.db_path(), backup_dir=paths.backups_dir())
    journal.replay(store)  # recover anything left by a crash
    cfg = load_config()
    return Service(store, flow.load(), proxy_mode=proxy_mode,
                   global_wip_limit=int(cfg.get("global_wip_limit", 10)))
