"""Human-queue watchdog and durable operator notification (#51, #81).

#51 watchdog: detects items waiting on the operator (pending gates, blocked cards,
unanswered @operator mentions) older than an SLA (default 8 h, configurable),
groups reminders in batches of at most 3, never repeats a reminder for the same
item within the SLA window.

#81 notification: durable receipt stored in the DB (notification id, item, channel,
sent_at, acknowledged_at) with a pluggable channel (default: local file outbox +
thread system message; no network).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .store import Store, new_id

DEFAULT_SLA_HOURS: float = 8.0
DEFAULT_BATCH_SIZE: int = 3
CHANNEL_OUTBOX: str = "outbox"
CHANNELS: tuple[str, ...] = (CHANNEL_OUTBOX,)
ITEM_KINDS: tuple[str, ...] = ("pending_gate", "blocked_card", "operator_mention")
MAX_ITEMS_PER_RUN: int = 30  # FINDING-L38: one run never floods the operator
# FINDING-L38: a real mention is "@operator" as a word, outside quoted lines ("> ...") and code spans.
_MENTION = re.compile(r"(?<![\w@`])@operator\b")


def _mentions_operator(text: str | None, mentions: str | None) -> bool:
    try:
        if "operator" in (json.loads(mentions or "[]") or []):
            return True
    except (ValueError, TypeError):
        pass
    for line in (text or "").splitlines():
        if line.lstrip().startswith(">"):
            continue
        if _MENTION.search(re.sub(r"`[^`]*`", "", line)):
            return True
    return False

# Gate-review phases -> gate name (from flows/default.json)
_GATE_PHASES: dict[str, str] = {
    "prd_review": "prd",
    "trd_review": "trd",
    "summary_review": "summary",
    "plan_review": "plan_review",
}
# Gate name -> document kind used to verify approval
_GATE_DOC_KIND: dict[str, str] = {
    "prd": "prd",
    "trd": "trd",
    "summary": "summary",
    "plan_review": "trd",
}
_APPROVED_VERDICTS = frozenset(("approved", "approved_with_condition"))


def _sla_cutoff(now_ts: float, sla_hours: float) -> float:
    return now_ts - sla_hours * 3600.0


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------

def scan_pending(store: Store, now_ts: float, sla_hours: float = DEFAULT_SLA_HOURS) -> list[dict]:
    """Return pending items older than *sla_hours* that need operator attention.

    Each item is a dict with keys:
      item_kind, item_ref, demand_id, age_seconds, description
    """
    cutoff = _sla_cutoff(now_ts, sla_hours)
    conn = store.conn
    items: list[dict] = []

    # ------------------------------------------------------------------
    # 1. Pending gates: open demands stuck in a gate-review phase
    #    where the last demand-level transition to that phase is older
    #    than sla_hours and no approved decision exists for that gate.
    # ------------------------------------------------------------------
    ph_placeholders = ",".join("?" * len(_GATE_PHASES))
    rows = conn.execute(
        "SELECT d.id AS demand_id, d.phase "
        "FROM demands d "
        f"WHERE d.status='open' AND d.phase IN ({ph_placeholders}) "
        "AND EXISTS ("
        "  SELECT 1 FROM transitions t "
        "  WHERE t.demand_id=d.id AND t.card_id IS NULL "
        "  AND t.to_state=d.phase AND t.created_at < ?"
        ")",
        list(_GATE_PHASES.keys()) + [cutoff],
    ).fetchall()

    for row in rows:
        gate = _GATE_PHASES[row["phase"]]
        doc_kind = _GATE_DOC_KIND[gate]
        # Has any document been saved for this gate?
        doc_row = conn.execute(
            "SELECT version, created_at FROM documents WHERE demand_id=? AND kind=? ORDER BY version DESC LIMIT 1",
            (row["demand_id"], doc_kind),
        ).fetchone()
        if doc_row is None:
            # Gate not yet entered (no document) — not actionable
            continue
        # Is the latest decision for this gate an approval of the latest doc?
        dec_row = conn.execute(
            "SELECT verdict, doc_version FROM decisions "
            "WHERE demand_id=? AND gate=? ORDER BY created_at DESC LIMIT 1",
            (row["demand_id"], gate),
        ).fetchone()
        is_approved = (
            dec_row is not None
            and dec_row["verdict"] in _APPROVED_VERDICTS
            and dec_row["doc_version"] == doc_row["version"]
        )
        if is_approved:
            continue
        ts_row = conn.execute(
            "SELECT id, created_at FROM transitions "
            "WHERE demand_id=? AND card_id IS NULL AND to_state=? ORDER BY id DESC LIMIT 1",
            (row["demand_id"], row["phase"]),
        ).fetchone()
        if ts_row is None:
            continue
        started = max(ts_row['created_at'], doc_row['created_at'])
        if started >= cutoff:
            continue
        age_s = now_ts - started
        items.append({
            "item_kind": "pending_gate",
            "item_ref": f"{row['demand_id']}:{gate}:{ts_row['id']}:v{doc_row['version']}",
            "demand_id": row["demand_id"],
            "age_seconds": age_s,
            "description": (
                f"Gate '{gate}' pending operator approval on demand {row['demand_id']} "
                f"(waiting {age_s / 3600:.1f} h)"
            ),
        })

    # ------------------------------------------------------------------
    # 2. Blocked cards: blocked=1 and last 'blocked' transition older
    #    than sla_hours.
    # ------------------------------------------------------------------
    block_rows = conn.execute(
        "SELECT c.id AS card_id, c.demand_id FROM cards c "
        "WHERE c.blocked=1 AND c.level != 'epic' "
        "AND EXISTS ("
        "  SELECT 1 FROM transitions t "
        "  WHERE t.card_id=c.id AND t.to_state='blocked' AND t.created_at < ?"
        ")",
        (cutoff,),
    ).fetchall()
    for row in block_rows:
        ts_row = conn.execute(
            "SELECT id, created_at FROM transitions "
            "WHERE card_id=? AND to_state='blocked' ORDER BY id DESC LIMIT 1",
            (row["card_id"],),
        ).fetchone()
        if ts_row is None or ts_row['created_at'] >= cutoff:
            continue
        age_s = now_ts - ts_row['created_at']
        items.append({
            "item_kind": "blocked_card",
            "item_ref": f"{row['card_id']}:{ts_row['id']}",
            "demand_id": row["demand_id"],
            "age_seconds": age_s,
            "description": (
                f"Card {row['card_id']} has been blocked for {age_s / 3600:.1f} h "
                f"(demand {row['demand_id']})"
            ),
        })

    # ------------------------------------------------------------------
    # 3. Unanswered @operator mentions: messages older than sla_hours
    #    that mention @operator and have no subsequent operator reply in
    #    the same demand.
    # ------------------------------------------------------------------
    mention_rows = conn.execute(
        "SELECT m.id AS msg_id, m.demand_id, m.created_at, m.text, m.mentions "
        "FROM messages m "
        "WHERE m.created_at < ? "
        "  AND m.demand_id IS NOT NULL "
        "  AND m.author NOT IN ('operator', 'nusm-notify') "
        "  AND (m.text LIKE '%@operator%' OR m.mentions LIKE '%\"operator\"%') "
        "AND NOT EXISTS ("
        "  SELECT 1 FROM messages o "
        "  WHERE o.demand_id=m.demand_id AND o.author='operator' AND o.id > m.id"
        ")",
        (cutoff,),
    ).fetchall()
    for row in mention_rows:
        if not _mentions_operator(row["text"], row["mentions"]):
            continue
        age_s = now_ts - row["created_at"]
        items.append({
            "item_kind": "operator_mention",
            "item_ref": str(row["msg_id"]),
            "demand_id": row["demand_id"],
            "age_seconds": age_s,
            "description": (
                f"Message {row['msg_id']} in demand {row['demand_id']} "
                f"mentions @operator with no reply ({age_s / 3600:.1f} h ago)"
            ),
        })

    return items


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

def already_notified(
    store: Store,
    item_kind: str,
    item_ref: str,
    now_ts: float,
    sla_hours: float = DEFAULT_SLA_HOURS,
) -> bool:
    """Acknowledging a reminder does not make its occurrence new again."""
    row = store.conn.execute(
        "SELECT 1 FROM notifications WHERE item_kind=? AND item_ref=? LIMIT 1",
        (item_kind, item_ref),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------

def _write_outbox(outbox_dir: Path, nid: str, payload: dict) -> Path:
    outbox_dir.mkdir(parents=True, exist_ok=True)
    p = outbox_dir / f"{nid}.json"
    staging = p.with_suffix('.tmp')
    try:
        staging.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        staging.replace(p)
    finally:
        staging.unlink(missing_ok=True)
    return p


def send_notification(
    store: Store,
    demand_id: str | None,
    item_kind: str,
    item_ref: str,
    description: str,
    channel: str,
    batch_id: str,
    now_ts: float,
    outbox_dir: Path | None = None,
) -> str | None:
    """Publish a receipt and file; return None if this occurrence already won delivery."""
    if item_kind not in ITEM_KINDS:
        raise ValueError(f"item_kind must be one of {ITEM_KINDS}, got {item_kind!r}")
    if channel not in CHANNELS:
        raise ValueError(f"channel must be one of {CHANNELS}, got {channel!r}")

    from uuid import NAMESPACE_URL, uuid5
    # Reuse the filename on retry even after a crash between rename and DB commit.
    nid = 'ntf_' + uuid5(NAMESPACE_URL, f'nowuseeme:{item_kind}:{item_ref}').hex

    # Channel: write outbox JSON file
    if outbox_dir is None:
        from . import paths
        outbox_dir = paths.data_dir() / "outbox"
    payload = {
        "id": nid,
        "demand_id": demand_id,
        "item_kind": item_kind,
        "item_ref": item_ref,
        "description": description,
        "channel": channel,
        "batch_id": batch_id,
        "sent_at": now_ts,
    }
    # FINDING-L36/L37: the receipt and the thread message commit together; the outbox file is staged
    # before the commit and published after it, and a failed publish removes the receipt so a retry
    # can deliver again. No failure is swallowed and no orphan file is left behind.
    outbox_dir.mkdir(parents=True, exist_ok=True)
    final = outbox_dir / f"{nid}.json"
    staging = outbox_dir / f"{nid}.json.tmp"
    staging.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        with store.write() as c:
            inserted = c.execute(
                "INSERT INTO notifications(id,demand_id,item_kind,item_ref,channel,sent_at,batch_id) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(item_kind,item_ref) DO NOTHING",
                (nid, demand_id, item_kind, item_ref, channel, now_ts, batch_id),
            )
            if not inserted.rowcount:
                return None
            msg_id = None
            if demand_id is not None:
                msg_id = c.execute(
                    "INSERT INTO messages"
                    "(demand_id, author, kind, text, mentions, created_at) "
                    "VALUES (?, 'nusm-notify', 'system', ?, '[]', ?)",
                    (demand_id, description, now_ts),
                ).lastrowid
        try:
            staging.replace(final)
        except OSError:
            with store.write() as c:
                c.execute("DELETE FROM notifications WHERE id=?", (nid,))
                if msg_id is not None:
                    c.execute("DELETE FROM messages WHERE id=?", (msg_id,))
            raise
    finally:
        staging.unlink(missing_ok=True)
    return nid


# ---------------------------------------------------------------------------
# Watchdog
# ---------------------------------------------------------------------------

def run_watchdog(
    store: Store,
    sla_hours: float = DEFAULT_SLA_HOURS,
    batch_size: int = DEFAULT_BATCH_SIZE,
    channel: str = CHANNEL_OUTBOX,
    outbox_dir: Path | None = None,
    _now: float | None = None,
) -> list[dict]:
    """Scan pending items, skip already-notified ones, send in batches.

    Returns a list of batch dicts:
      {batch_id, count, notifications: [{notification_id, item_kind, item_ref, ...}]}
    """
    now_ts = _now if _now is not None else time.time()
    if not 1 <= batch_size <= DEFAULT_BATCH_SIZE:
        raise ValueError('batch_size must be between 1 and 3')
    items = scan_pending(store, now_ts, sla_hours)
    to_notify = [
        item for item in items
        if not already_notified(store, item["item_kind"], item["item_ref"], now_ts, sla_hours)
    ][:MAX_ITEMS_PER_RUN]
    if not to_notify:
        return []

    sent_batches: list[dict] = []
    for start in range(0, len(to_notify), batch_size):
        batch = to_notify[start : start + batch_size]
        batch_id = new_id("bat")
        notifications = []
        for item in batch:
            nid = send_notification(
                store,
                item["demand_id"],
                item["item_kind"],
                item["item_ref"],
                item["description"],
                channel,
                batch_id,
                now_ts,
                outbox_dir=outbox_dir,
            )
            if nid is not None:
                notifications.append({"notification_id": nid, **item})
        if notifications:
            sent_batches.append({"batch_id": batch_id, "count": len(notifications), "notifications": notifications})

    return sent_batches


# ---------------------------------------------------------------------------
# Acknowledgement and listing
# ---------------------------------------------------------------------------

def acknowledge(store: Store, notification_id: str, _now: float | None = None) -> None:
    """Mark a notification as acknowledged."""
    now_ts = _now if _now is not None else time.time()
    row = store.conn.execute(
        "SELECT id FROM notifications WHERE id=?", (notification_id,)
    ).fetchone()
    if row is None:
        from .service import Refused
        raise Refused("not_found", f"notification {notification_id!r} not found")
    with store.write() as c:
        c.execute(
            "UPDATE notifications SET acknowledged_at=COALESCE(acknowledged_at, ?) WHERE id=?",
            (now_ts, notification_id),
        )


def list_notifications(
    store: Store,
    demand_id: str | None = None,
    unacked_only: bool = False,
) -> list[dict]:
    """List notifications, optionally filtered by demand or unacknowledged status."""
    sql = (
        "SELECT id, demand_id, item_kind, item_ref, channel, "
        "sent_at, acknowledged_at, batch_id FROM notifications"
    )
    params: list = []
    conds: list[str] = []
    if demand_id is not None:
        conds.append("demand_id=?")
        params.append(demand_id)
    if unacked_only:
        conds.append("acknowledged_at IS NULL")
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY sent_at DESC"
    return [dict(r) for r in store.conn.execute(sql, params).fetchall()]
