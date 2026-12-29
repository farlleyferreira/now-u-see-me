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
from secrets import token_urlsafe as _new_secret
from concurrent.futures import Future
from typing import TYPE_CHECKING

from .store import Store, new_id, now

if TYPE_CHECKING:
    pass

# Default global quota for concurrent auto-sessions.
DEFAULT_MAX_CONCURRENT = 3
START_TIMEOUT = 30.0  # seconds the board waits for the worker to claim its reservation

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
    sid = new_id("asn")
    with store.write() as c:
        if _demand_locked(c, demand_id):
            raise DemandLocked(demand_id)
        if _count_active(c) >= max_concurrent:
            raise QuotaExceeded(max_concurrent)
        c.execute(
            "INSERT INTO auto_sessions(id, demand_id, agent, token, status, triggered_by_gate, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (sid, demand_id, agent, "", "reserved", triggered_by_gate, now()),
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


def _default_runner():
    """Bind the Hermes runner to this session's connection and private credential."""
    from . import flow
    from .adapters import hermes
    from .service import Service

    def _runner(db, session_id, demand_id, agent, task):
        return hermes.run_agent(Service(db, flow.load()), demand_id, agent, task,
                                auto_session_id=session_id, session_secret=_new_secret())["ok"]
    return _runner


def dispatch(
    store: Store,
    token: str,
    demand_id: str,
    agent: str,
    task: str,
    runner=None,
) -> bool:
    """Start a committed reservation only; release it if the worker cannot be initialized."""
    started = Future()
    default_runner = None if runner is not None else _default_runner()

    def work():
        try:
            # Fresh connection: the board connection must not cross worker threads.
            db = Store(store.path)
            try:
                with db.write() as c:
                    claimed = c.execute(
                        "UPDATE auto_sessions SET status='running' WHERE id=? AND demand_id=? "
                        "AND agent=? AND status='reserved'", (token, demand_id, agent)).rowcount
                started.set_result(bool(claimed))
                if claimed:
                    ok = False
                    try:
                        if runner is not None:
                            ok = runner(demand_id, agent, task)
                        elif default_runner is not None:
                            ok = default_runner(db, token, demand_id, agent, task)
                    finally:
                        release(db, token, success=bool(ok))
            finally:
                db.close()
        except Exception:  # noqa: BLE001 — never crash the board
            if not started.done():
                started.set_exception(RuntimeError("auto-session worker failed to initialize"))

    try:
        if runner is None and default_runner is None:
            raise RuntimeError("no runner available")
        threading.Thread(target=work, daemon=True).start()
        return started.result(timeout=START_TIMEOUT)  # FINDING-L9: never hang the board's decide call
    except Exception:  # noqa: BLE001
        with store.write() as c:
            c.execute(
                "UPDATE auto_sessions SET status='failed', finished_at=? WHERE id=? "
                "AND demand_id=? AND agent=? AND status='reserved'",
                (now(), token, demand_id, agent))
        return False


def auto_dispatch_after_decision(
    store: Store,
    demand_id: str,
    gate: str,
    verdict: str,
    max_concurrent: int = DEFAULT_MAX_CONCURRENT,
    runner=None,
) -> str | None:
    """Dispatch an approved gate only after reservation commits; never fail the decision."""
    agent = GATE_NEXT_AGENT.get(gate)
    if not agent or verdict not in ("approved", "approved_with_condition"):
        return None
    try:
        token = reserve(store, demand_id, agent, triggered_by_gate=gate,
                        max_concurrent=max_concurrent)
    except AutoSessionError:
        return None
    return token if dispatch(store, token, demand_id, agent, GATE_NEXT_TASK[gate], runner) else None
