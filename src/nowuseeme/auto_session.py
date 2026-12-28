"""Auto-session mode B: triggered by a board gate decision.

When the operator approves a gate from the board, this module:
1. Checks global quota (max concurrent auto-sessions).
2. Locks the demand (one auto-session per demand at a time).
3. Reserves a slot in the ``auto_sessions`` DB table.
4. Dispatches the next agent in a background thread via the Hermes adapter.

The whole subsystem is best-effort: errors during dispatch are logged to the
auto_sessions row (status='failed') and never bubble up to the board HTTP
handler that triggered the decision.
"""
from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

from .store import Store, new_id, now

if TYPE_CHECKING:
    pass

# Default global quota for concurrent auto-sessions.
DEFAULT_MAX_CONCURRENT = 3

# Which agent runs next after each gate is approved.
# Gates: prd_review, trd_review, summary_review, plan_review
GATE_NEXT_AGENT: dict[str, str] = {
    "prd": "architect-agent",       # architect writes TRD after PRD is approved
    "trd": "planner-agent",         # planner creates cards after TRD is approved
    "summary": "product-agent",     # product creates execution cards after summary is approved
    "plan_review": "architect-agent",  # architect advances to execution after plan is approved
}

# Default task description dispatched to each next agent.
GATE_NEXT_TASK: dict[str, str] = {
    "prd": "The PRD was approved by the operator. Advance the phase and begin the TRD draft.",
    "trd": "The TRD was approved by the operator. Advance to planning and create all task cards.",
    "summary": "The summary was approved by the operator. Advance to execution and create task cards.",
    "plan_review": "The plan was approved by the operator. Review the plan, advance to execution and mention @developer-agent.",
}

# Active statuses (demand is locked when any of these exist for it).
_ACTIVE_STATUSES = ("reserved", "running")


class AutoSessionError(Exception):
    """Base class for auto-session errors."""
    def __init__(self, code: str, reason: str):
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


class QuotaExceeded(AutoSessionError):
    def __init__(self, limit: int):
        super().__init__("quota_exceeded",
                         f"global auto-session quota reached ({limit} concurrent sessions)")


class DemandLocked(AutoSessionError):
    def __init__(self, demand_id: str):
        super().__init__("demand_locked",
                         f"demand {demand_id} already has an active auto-session")


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------

def _count_active(conn) -> int:
    row = conn.execute(
        "SELECT count(*) FROM auto_sessions WHERE status IN ('reserved','running')"
    ).fetchone()
    return row[0] if row else 0


def _demand_locked(conn, demand_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM auto_sessions WHERE demand_id=? AND status IN ('reserved','running') LIMIT 1",
        (demand_id,),
    ).fetchone()
    return row is not None


def reserve(
    store: Store,
    demand_id: str,
    agent: str,
    triggered_by_gate: str | None = None,
    max_concurrent: int = DEFAULT_MAX_CONCURRENT,
) -> str:
    """Reserve a quota slot and lock the demand.

    Returns the auto-session token (a new unique ID).
    Raises :class:`DemandLocked` or :class:`QuotaExceeded` on conflict.
    """
    conn = store.conn
    if _demand_locked(conn, demand_id):
        raise DemandLocked(demand_id)
    if _count_active(conn) >= max_concurrent:
        raise QuotaExceeded(max_concurrent)
    sid = new_id("asn")
    with store.write() as c:
        c.execute(
            "INSERT INTO auto_sessions(id, demand_id, agent, token, status, triggered_by_gate, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (sid, demand_id, agent, sid, "reserved", triggered_by_gate, now()),
        )
    return sid


def release(store: Store, token: str, success: bool = True) -> None:
    """Mark an auto-session as done or failed."""
    status = "done" if success else "failed"
    with store.write() as c:
        c.execute(
            "UPDATE auto_sessions SET status=?, finished_at=? WHERE id=?",
            (status, now(), token),
        )


def _run_in_thread(
    store_path,
    token: str,
    demand_id: str,
    agent: str,
    task: str,
    runner,
) -> None:
    """Background thread: set status=running, call runner, mark done/failed."""
    # Open a fresh store connection in this thread.
    store = Store(store_path)
    try:
        with store.write() as c:
            c.execute(
                "UPDATE auto_sessions SET status='running' WHERE id=?", (token,)
            )
        ok = runner(demand_id, agent, task)
        release(store, token, success=bool(ok))
    except Exception:  # noqa: BLE001 — best-effort; never crash the board
        try:
            release(store, token, success=False)
        except Exception:  # noqa: BLE001
            pass
    finally:
        store.close()


def dispatch(
    store: Store,
    token: str,
    demand_id: str,
    agent: str,
    task: str,
    runner=None,
) -> bool:
    """Dispatch a headless agent session in a background thread.

    ``runner`` is a callable ``(demand_id, agent, task) -> bool``.
    When *None* the Hermes adapter's ``run_agent`` is used as a default.
    Returns True if the thread was started (the session may still fail later).
    """
    if runner is None:
        runner = _default_runner()
    if runner is None:
        # No adapter available; mark as failed immediately.
        release(store, token, success=False)
        return False
    t = threading.Thread(
        target=_run_in_thread,
        args=(store.path, token, demand_id, agent, task, runner),
        daemon=True,
    )
    t.start()
    return True


def _default_runner():
    """Return a runner backed by the Hermes adapter, or None if unavailable."""
    try:
        from .adapters import hermes as _hermes
        from . import app as _app

        def _runner(demand_id: str, agent: str, task: str) -> bool:
            svc = _app.open_service()
            try:
                result = _hermes.run_agent(svc, demand_id, agent, task)
                return result.get("ok", False)
            finally:
                svc.store.close()

        return _runner
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# High-level entry point called by board.decide()
# ---------------------------------------------------------------------------

def auto_dispatch_after_decision(
    store: Store,
    demand_id: str,
    gate: str,
    verdict: str,
    max_concurrent: int = DEFAULT_MAX_CONCURRENT,
    runner=None,
) -> str | None:
    """Trigger mode-B auto-session if verdict is 'approved' and an agent mapping exists.

    Returns the auto-session token, or None if no dispatch was made.
    Errors are suppressed (best-effort): the board decision is never rolled back
    because auto-session failed.
    """
    if verdict not in ("approved", "approved_with_condition"):
        return None
    agent = GATE_NEXT_AGENT.get(gate)
    if not agent:
        return None
    task = GATE_NEXT_TASK.get(gate, f"The {gate} gate was approved. Continue the flow.")
    try:
        token = reserve(store, demand_id, agent, triggered_by_gate=gate,
                        max_concurrent=max_concurrent)
    except AutoSessionError:
        return None
    try:
        dispatch(store, token, demand_id, agent, task, runner=runner)
    except Exception:  # noqa: BLE001
        try:
            release(store, token, success=False)
        except Exception:  # noqa: BLE001
            pass
        return None
    return token
