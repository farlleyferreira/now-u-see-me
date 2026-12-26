"""Cycle report: every number is computed from the database by code. Missing data renders as '—'."""
from __future__ import annotations

from collections import defaultdict

from .store import Store

DASH = "—"


def compute(store: Store, demand_id: str) -> dict:
    c = store.conn
    d = c.execute("SELECT * FROM demands WHERE id=?", (demand_id,)).fetchone()
    phase_rows = c.execute("SELECT from_state, to_state, created_at FROM transitions WHERE demand_id=? AND card_id IS NULL "
                           "ORDER BY id", (demand_id,)).fetchall()
    durations: dict = {}
    for a, b in zip(phase_rows, phase_rows[1:]):
        durations[a["to_state"]] = durations.get(a["to_state"], 0.0) + (b["created_at"] - a["created_at"])

    # Human wait: from the document version the operator decided on being saved, to that decision.
    human_wait = None
    for dec in c.execute("SELECT gate, doc_version, created_at FROM decisions WHERE demand_id=? AND by_proxy=0",
                         (demand_id,)).fetchall():
        doc = c.execute("SELECT created_at FROM documents WHERE demand_id=? AND kind=? AND version=?",
                        (demand_id, dec["gate"], dec["doc_version"])).fetchone()
        if doc is not None:
            human_wait = (human_wait or 0.0) + max(0.0, dec["created_at"] - doc[0])

    card_tr = c.execute("SELECT card_id, from_state, to_state FROM transitions WHERE demand_id=? AND card_id IS NOT NULL",
                        (demand_id,)).fetchall()
    dev_qa = sum(1 for r in card_tr if (r["from_state"], r["to_state"]) == ("qa", "dev"))
    sec_ret = sum(1 for r in card_tr if (r["from_state"], r["to_state"]) == ("security", "dev"))
    reached = {r["card_id"] for r in card_tr if r["to_state"] == "validation"}
    bounced = {r["card_id"] for r in card_tr if (r["from_state"], r["to_state"]) == ("qa", "dev")}
    fpy = (len(reached - bounced) / len(reached)) if reached else None

    claims: dict = defaultdict(lambda: defaultdict(int))
    for r in c.execute("SELECT agent, coalesce(verdict,'unchecked') v, count(*) n FROM claims WHERE demand_id=? "
                       "GROUP BY agent, v", (demand_id,)):
        claims[r["agent"]][r["v"]] = r["n"]

    tokens = None
    runs = c.execute("SELECT agent, sum(input_tokens) i, sum(output_tokens) o, "
                     "sum(cache_read) cr, sum(cache_write) cw, count(*) n "
                     "FROM runs WHERE demand_id=? GROUP BY agent", (demand_id,)).fetchall()
    if runs:
        tokens = {r["agent"]: {"input": r["i"], "output": r["o"], "cache_read": r["cr"], "cache_write": r["cw"],
                               "calls": r["n"]} for r in runs}
    fails = {r["status"]: r["n"] for r in c.execute(
        "SELECT status, count(*) n FROM runs WHERE demand_id=? GROUP BY status", (demand_id,))}
    proxy = c.execute("SELECT count(*) FROM decisions WHERE demand_id=? AND by_proxy=1", (demand_id,)).fetchone()[0]
    return {
        "demand": {"id": demand_id, "title": d["title"] if d else None, "track": d["track"] if d else None,
                   "status": d["status"] if d else None},
        "phase_durations_s": durations or None,
        "human_wait_s": human_wait,
        "dev_qa_loops": dev_qa,
        "security_returns": sec_ret,
        "fpy": fpy,
        "claims": {a: dict(v) for a, v in claims.items()} or None,
        "tokens": tokens,
        "operational_failures": fails.get("operational_failure", 0) if runs else None,
        "quality_failures": dev_qa + sec_ret,  # rework: cards sent back to dev by QA or security
        "by_proxy_decisions": proxy,
    }


def _fmt(v) -> str:
    if v is None:
        return DASH
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def render_markdown(data: dict) -> str:
    d = data["demand"]
    out = [f"# Cycle report — {d['title'] or DASH}", "",
           f"- Demand: `{d['id']}` · track: {_fmt(d['track'])} · status: {_fmt(d['status'])}",
           f"- Decisions taken by proxy (not by the operator): {data['by_proxy_decisions']}", "",
           "## Flow", "", "| Phase | Seconds |", "|---|---|"]
    for k, v in (data["phase_durations_s"] or {}).items():
        out.append(f"| {k} | {_fmt(v)} |")
    if not data["phase_durations_s"]:
        out.append(f"| {DASH} | {DASH} |")
    out += ["", f"- Human wait at gates (s): {_fmt(data['human_wait_s'])}",
            f"- Dev ↔ QA loops: {data['dev_qa_loops']}", f"- Security returns to dev: {data['security_returns']}",
            f"- First-pass yield in QA: {_fmt(data['fpy'])}",
            f"- Operational failures (crash/limit/timeout): {_fmt(data['operational_failures'])} · Quality failures (rework): {_fmt(data['quality_failures'])}",
            "", "## Verified claims", "", "| Agent | verified | contradicted | unverifiable | no_evidence | unchecked |",
            "|---|---|---|---|---|---|"]
    for agent, v in (data["claims"] or {}).items():
        out.append(f"| {agent} | " + " | ".join(str(v.get(k, 0)) for k in
                                               ("verified", "contradicted", "unverifiable", "no_evidence", "unchecked")) + " |")
    if not data["claims"]:
        out.append(f"| {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} |")
    out += ["", "## Tokens", "", "| Agent | calls | input | output | cache read | cache write |", "|---|---|---|---|---|---|"]
    for agent, v in (data["tokens"] or {}).items():
        out.append(f"| {agent} | {v['calls']} | {_fmt(v['input'])} | {_fmt(v['output'])} | {_fmt(v['cache_read'])} | {_fmt(v['cache_write'])} |")
    if not data["tokens"]:
        out.append(f"| {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} |")
    out += ["", "## Methodology & limitations", "",
            "- Every number above is computed by code from the Now U See Me database; no model estimates numbers.",
            "- `—` means there is no data, not zero.",
            "- Verified claims only cover statements the agents registered; unregistered statements are not measured.",
            "- Production metrics (deploys, incidents) are out of the kit's reach: the flow ends at ready-for-merge."]
    return "\n".join(out) + "\n"
