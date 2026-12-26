"""Apply journal entries to the store. Entries carry generic, whitelisted row operations."""
from __future__ import annotations

import base64
import re

from .store import Store, now

TABLES = {
    "projects", "demands", "messages", "decisions", "documents", "cards", "criteria", "transitions",
    "evidence", "runs", "claims", "deletions", "checkpoints", "sessions",
}
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


class ApplyError(Exception):
    pass


def _decode(v):
    if isinstance(v, dict) and set(v) == {"__b64__"}:
        return base64.b64decode(v["__b64__"])
    return v


def _check(table: str, cols) -> None:
    if table not in TABLES:
        raise ApplyError(f"table not allowed: {table}")
    for c in cols:
        if not _IDENT.match(c):
            raise ApplyError(f"bad column name: {c}")


def _where(where: dict):
    _check("projects", where.keys())  # identifier check only
    if not where:
        raise ApplyError("empty where clause")
    return " AND ".join(f"{k}=?" for k in where), [_decode(v) for v in where.values()]


def apply(store: Store, entry: dict) -> dict:
    """Apply one entry atomically, at most once (idempotency by entry key)."""
    key = entry["key"]
    rowids: list[int | None] = []
    counts: list[int] = []
    with store.write() as c:
        if c.execute("SELECT 1 FROM applied WHERE key=?", (key,)).fetchone():
            return {"skipped": True, "rowids": [], "counts": []}
        for op in entry["ops"]:
            kind, table = op["op"], op["table"]
            if kind == "insert":
                row = op["row"]
                _check(table, row.keys())
                cols = ",".join(row)
                marks = ",".join("?" for _ in row)
                cur = c.execute(f"INSERT INTO {table}({cols}) VALUES({marks})", [_decode(v) for v in row.values()])
                rowids.append(cur.lastrowid)
            elif kind == "update":
                _check(table, op["set"].keys())
                sets = ",".join(f"{k}=?" for k in op["set"])
                w, wv = _where(op["where"])
                cur = c.execute(f"UPDATE {table} SET {sets} WHERE {w}", [_decode(v) for v in op["set"].values()] + wv)
                counts.append(cur.rowcount)
            elif kind == "delete":
                _check(table, ())
                w, wv = _where(op["where"])
                cur = c.execute(f"DELETE FROM {table} WHERE {w}", wv)
                counts.append(cur.rowcount)
            else:
                raise ApplyError(f"unknown op: {kind}")
        c.execute("INSERT INTO applied(key, applied_at) VALUES(?,?)", (key, now()))
    return {"skipped": False, "rowids": rowids, "counts": counts}
