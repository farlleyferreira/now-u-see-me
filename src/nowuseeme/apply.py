"""Apply journal entries to the store. Entries carry whitelisted row operations."""
from __future__ import annotations

import base64
import json
import re
import sqlite3

from .store import Store, now

TABLES = {
    "projects", "demands", "messages", "decisions", "documents", "cards", "criteria", "transitions",
    "evidence", "runs", "claims", "deletions", "checkpoints", "sessions", "card_deps",
    "atlas_rules", "atlas_tech", "cycle_snapshots", "threat_models", "security_findings", "notifications",
    "dispatcher_items", "card_audits",
}
# Which tables each entry kind may touch (a hand-written journal file cannot delete rows via "message").
KIND_TABLES = {
    "project": {"projects"}, "demand": {"demands", "transitions"}, "message": {"messages"},
    "track": {"demands", "messages"}, "document": {"documents"}, "decision": {"decisions"},
    "phase": {"demands", "transitions", "cycle_snapshots"}, "card": {"cards"}, "transition": {"cards", "transitions"},
    "criterion": {"criteria"}, "evidence": {"evidence"}, "claim": {"claims"}, "claim_verdicts": {"claims"},
    "run": {"runs"}, "checkpoint": {"checkpoints"}, "session": {"sessions"},
    "card_dep": {"card_deps"}, "atlas": {"atlas_rules", "atlas_tech"},
    "threat_model": {"threat_models"}, "finding": {"security_findings"},
    "finding_triage": {"security_findings"},
    "deletion": TABLES - {"projects", "sessions", "checkpoints"},
    "restart_phase": {"demands", "transitions"},
    "dispatcher": {"dispatcher_items"},
    "card_unlock": {"cards", "transitions", "card_audits"},
    "card_retry": {"cards", "transitions", "criteria", "card_audits", "dispatcher_items"},
    "card_verify": {"card_audits"},
    "project_delete": {"projects", "deletions"},
}
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


class ApplyError(Exception):
    pass


class TransientError(Exception):
    """The database is busy/locked/unavailable: keep the entry and retry later."""


def _decode(v):
    if isinstance(v, dict) and set(v) == {"__b64__"}:
        return base64.b64decode(v["__b64__"])
    return v


def _check(kind: str, table: str, cols) -> None:
    if table not in TABLES or table not in KIND_TABLES.get(kind, set()):
        raise ApplyError(f"table not allowed for {kind}: {table}")
    for c in cols:
        if not _IDENT.match(c):
            raise ApplyError(f"bad column name: {c}")


def _where(kind, table, where: dict):
    _check(kind, table, where.keys())
    if not where:
        raise ApplyError("empty where clause")
    return " AND ".join(f"{k}=?" for k in where), [_decode(v) for v in where.values()]


def apply(store: Store, entry: dict) -> dict:
    """Apply one entry atomically, at most once (idempotency by entry key). Results are stored by key."""
    key, kind = entry["key"], entry["kind"]
    rowids: list = []
    counts: list = []
    try:
        with store.write() as c:
            prev = c.execute("SELECT result FROM applied WHERE key=?", (key,)).fetchone()
            if prev:
                res = json.loads(prev[0] or '{"rowids": [], "counts": []}')
                res["skipped"] = True
                return res
            for op in entry["ops"]:
                o, table = op["op"], op["table"]
                if o == "insert":
                    row = op["row"]
                    _check(kind, table, row.keys())
                    cols = ",".join(row)
                    marks = ",".join("?" for _ in row)
                    cur = c.execute(f"INSERT INTO {table}({cols}) VALUES({marks})", [_decode(v) for v in row.values()])
                    rowids.append(cur.lastrowid)
                elif o == "update":
                    _check(kind, table, op["set"].keys())
                    sets = ",".join(f"{k}=?" for k in op["set"])
                    w, wv = _where(kind, table, op["where"])
                    cur = c.execute(f"UPDATE {table} SET {sets} WHERE {w}",
                                    [_decode(v) for v in op["set"].values()] + wv)
                    counts.append(cur.rowcount)
                elif o == "delete":
                    w, wv = _where(kind, table, op["where"])
                    cur = c.execute(f"DELETE FROM {table} WHERE {w}", wv)
                    counts.append(cur.rowcount)
                else:
                    raise ApplyError(f"unknown op: {o}")
            result = {"rowids": rowids, "counts": counts}
            c.execute("INSERT INTO applied(key, result, applied_at) VALUES(?,?,?)", (key, json.dumps(result), now()))
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if any(s in msg for s in ("locked", "busy", "disk", "i/o", "unable to open", "readonly")):
            raise TransientError(str(exc)) from exc
        raise ApplyError(str(exc)) from exc
    return {"skipped": False, "rowids": rowids, "counts": counts}
