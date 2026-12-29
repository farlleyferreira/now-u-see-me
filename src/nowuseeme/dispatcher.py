"""Dispatcher queue policy (#77): claim TTL, retry counter (limit 2 -> gave_up),
rate-limit cooldown and promotion by parent.

Pure Python + SQLite (the store connection). No LLM. State lives in ``dispatcher_items``:
- ``waiting``: parent item held until its children complete (promotion by parent)
- ``queued``: eligible when ``available_at <= now``
- ``claimed``: held by an agent until ``claim_expires_at`` (claim TTL); expired claims return to
  ``queued`` and can be picked up by another worker
- ``done``
- ``gave_up``: reached ``max_attempts`` failures

``attempts`` counts failures, not claims: a rate-limited failure counts and schedules a cooldown
(``available_at = now + cooldown``) instead of an immediate retry.
"""
from __future__ import annotations

import time

from .redact import mask
from .store import Store, new_id

CLAIM_TTL = 300.0
MAX_ATTEMPTS = 2
COOLDOWN = 60.0
STATUSES = ("waiting", "queued", "claimed", "done", "gave_up")


def enqueue(
    store: Store,
    demand_id: str | None,
    card_id: str | None = None,
    *,
    parent_id: str | None = None,
    now: float | None = None,
    claim_ttl: float = CLAIM_TTL,
    max_attempts: int = MAX_ATTEMPTS,
    cooldown: float = COOLDOWN,
) -> str:
    """Add an item to the queue. If ``parent_id`` resolves to a queued parent item, the parent
    waits (``waiting``) until every child sharing ``parent_id`` is done."""
    t = time.time() if now is None else float(now)
    item_id = new_id("dsp")
    with store.write() as c:
        resolved_parent = parent_id
        if parent_id:
            parent = c.execute(
                "SELECT id, status FROM dispatcher_items WHERE id=? OR card_id=? "
                "ORDER BY CASE WHEN id=? THEN 0 ELSE 1 END LIMIT 1",
                (parent_id, parent_id, parent_id),
            ).fetchone()
            if parent is not None:
                resolved_parent = parent["id"]
                if parent["status"] == "queued":
                    c.execute(
                        "UPDATE dispatcher_items SET status='waiting', updated_at=? WHERE id=?",
                        (t, parent["id"]),
                    )
        c.execute(
            "INSERT INTO dispatcher_items(id, demand_id, card_id, parent_id, status, attempts, "
            "max_attempts, cooldown, available_at, claim_ttl, created_at, updated_at) "
            "VALUES (?,?,?,?,?,0,?,?,?,?,?,?)",
            (item_id, demand_id, card_id, resolved_parent, "queued", max_attempts, cooldown,
             t, claim_ttl, t, t),
        )
    return item_id


def get(store: Store, item_id: str) -> dict | None:
    row = store.conn.execute("SELECT * FROM dispatcher_items WHERE id=?", (item_id,)).fetchone()
    return dict(row) if row is not None else None


def list_items(store: Store, demand_id: str | None = None) -> list[dict]:
    if demand_id is None:
        rows = store.conn.execute("SELECT * FROM dispatcher_items ORDER BY rowid").fetchall()
    else:
        rows = store.conn.execute(
            "SELECT * FROM dispatcher_items WHERE demand_id=? ORDER BY rowid", (demand_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def reclaim_expired(store: Store, now: float | None = None) -> int:
    """Return expired claims (``claim_expires_at <= now``) to ``queued``."""
    t = time.time() if now is None else float(now)
    with store.write() as c:
        cur = c.execute(
            "UPDATE dispatcher_items SET status='queued', claimed_by=NULL, claimed_at=NULL, "
            "claim_expires_at=NULL, available_at=CASE WHEN available_at > ? THEN ? ELSE available_at END, "
            "updated_at=? WHERE status='claimed' AND claim_expires_at IS NOT NULL AND claim_expires_at <= ?",
            (t, t, t, t),
        )
        return cur.rowcount


def claim(
    store: Store,
    agent: str,
    *,
    item_id: str | None = None,
    now: float | None = None,
    ttl: float | None = None,
) -> dict | None:
    """Atomically claim the next eligible item (or the given item). Expired claims are reclaimed
    first. Returns the claimed row or None."""
    t = time.time() if now is None else float(now)
    reclaim_expired(store, now=t)
    with store.write() as c:
        sql = "SELECT * FROM dispatcher_items WHERE status='queued' AND available_at <= ?"
        args: list = [t]
        if item_id is not None:
            sql += " AND id=?"
            args.append(item_id)
        sql += " ORDER BY created_at, rowid LIMIT 1"
        row = c.execute(sql, args).fetchone()
        if row is None:
            return None
        expires = t + float(ttl if ttl is not None else (row["claim_ttl"] or CLAIM_TTL))
        cur = c.execute(
            "UPDATE dispatcher_items SET status='claimed', claimed_by=?, claimed_at=?, "
            "claim_expires_at=?, updated_at=? WHERE id=? AND status='queued'",
            (agent, t, expires, t, row["id"]),
        )
        if not cur.rowcount:
            return None
        claimed = c.execute("SELECT * FROM dispatcher_items WHERE id=?", (row["id"],)).fetchone()
        return dict(claimed)


def complete(
    store: Store,
    item_id: str,
    *,
    agent: str,
    now: float | None = None,
) -> bool:
    """Mark a claimed item done. Refuses an expired claim (it returns to queued) and a claim held
    by another agent (FINDING-L41: ``agent`` is required, so the owner check never gets skipped).
    Promotes the parent when its last child completes."""
    t = time.time() if now is None else float(now)
    with store.write() as c:
        row = c.execute("SELECT * FROM dispatcher_items WHERE id=?", (item_id,)).fetchone()
        if row is None or row["status"] != "claimed":
            return False
        if row["claimed_by"] != agent:
            return False
        if row["claim_expires_at"] is not None and row["claim_expires_at"] <= t:
            c.execute(
                "UPDATE dispatcher_items SET status='queued', claimed_by=NULL, claimed_at=NULL, "
                "claim_expires_at=NULL, available_at=?, updated_at=? WHERE id=?",
                (t, t, item_id),
            )
            return False
        c.execute(
            "UPDATE dispatcher_items SET status='done', updated_at=? WHERE id=?", (t, item_id)
        )
        parent_ref = row["parent_id"]
        if parent_ref:
            pending = c.execute(
                "SELECT count(*) FROM dispatcher_items WHERE parent_id=? AND status!='done'",
                (parent_ref,),
            ).fetchone()[0]
            if not pending:
                parent = c.execute(
                    "SELECT id, status FROM dispatcher_items WHERE id=? OR card_id=? LIMIT 1",
                    (parent_ref, parent_ref),
                ).fetchone()
                if parent is not None and parent["status"] == "waiting":
                    c.execute(
                        "UPDATE dispatcher_items SET status='queued', available_at=?, updated_at=? "
                        "WHERE id=?",
                        (t, t, parent["id"]),
                    )
        return True


def fail(
    store: Store,
    item_id: str,
    error: str,
    *,
    agent: str,
    rate_limited: bool = False,
    now: float | None = None,
) -> str:
    """Record a failure. Increments attempts; at ``max_attempts`` the item becomes ``gave_up``.
    Otherwise it returns to ``queued``; ``rate_limited`` delays it by ``cooldown`` seconds.
    Returns the resulting status (or the unchanged status when the claim is not valid)."""
    t = time.time() if now is None else float(now)
    with store.write() as c:
        row = c.execute("SELECT * FROM dispatcher_items WHERE id=?", (item_id,)).fetchone()
        if row is None:
            return ""
        if row["status"] != "claimed":
            return row["status"]
        if row["claimed_by"] != agent:
            return row["status"]
        if row["claim_expires_at"] is not None and row["claim_expires_at"] <= t:
            c.execute(
                "UPDATE dispatcher_items SET status='queued', claimed_by=NULL, claimed_at=NULL, "
                "claim_expires_at=NULL, available_at=?, updated_at=? WHERE id=?",
                (t, t, item_id),
            )
            return "queued"
        attempts = int(row["attempts"]) + 1
        if attempts >= int(row["max_attempts"]):
            status = "gave_up"
            available_at = row["available_at"]
        else:
            status = "queued"
            available_at = t + (float(row["cooldown"]) if rate_limited else 0.0)
        c.execute(
            "UPDATE dispatcher_items SET status=?, attempts=?, available_at=?, last_error=?, "
            "claimed_by=NULL, claimed_at=NULL, claim_expires_at=NULL, updated_at=? WHERE id=?",
            (status, attempts, available_at, mask(str(error or ""))[:2000], t, item_id),  # FINDING-L40
        )
        return status


def requeue(store: Store, item_id: str, *, now: float | None = None,
            reset_attempts: bool = True) -> bool:
    """Requeue a ``gave_up`` item (used by audited card retry)."""
    t = time.time() if now is None else float(now)
    with store.write() as c:
        row = c.execute("SELECT status FROM dispatcher_items WHERE id=?", (item_id,)).fetchone()
        if row is None or row["status"] == "done":
            return False
        sets = ("status='queued', available_at=?, last_error=NULL, claimed_by=NULL, claimed_at=NULL, "
                "claim_expires_at=NULL, updated_at=?")
        args: list = [t, t]
        if reset_attempts:
            sets += ", attempts=0"
        args.append(item_id)
        c.execute(f"UPDATE dispatcher_items SET {sets} WHERE id=?", args)
        return True
