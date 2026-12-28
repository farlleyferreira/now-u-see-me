"""Context packets: what each agent sees for one task, assembled from the database."""
from __future__ import annotations

import json

from . import security
from .redact import mask, mask_obj
from .skills_router import route as _route_skills
from .store import Store

HONESTY_RULES = (
    "Honesty rules (non-negotiable):\n"
    "- Never invent facts. Every factual claim carries evidence (file:line, commit, test, criterion id) "
    "and is registered with nusm_add_claim.\n"
    "- If something is missing, look it up with nusm_context/nusm_read_thread or ask; never assume.\n"
    "- Do not agree with the operator when the evidence says otherwise; say so with the evidence.\n"
    "- Never widen scope without an approved decision. A direct question to you is not an authorization."
)
PROJECT_DOC_CHARS = 4000


def _deps(raw) -> list:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


NEXT_STEP = {
    ("lean", "interview"): "product-agent: interview; nusm_set_track; save kind=summary; nusm_advance_phase "
                           "(-> summary_review); ask the operator to approve the summary.",
    ("full", "interview"): "product-agent: interview; nusm_set_track; save prd and prd_agent; nusm_advance_phase "
                           "(-> prd_review); ask the operator to approve the PRD.",
    ("any", "summary_review"): "Waiting for the operator's decision on the summary. Once approved: product-agent "
                               "advances to execution, creates task cards with criteria, mentions @developer-agent.",
    ("any", "prd_review"): "Waiting for the operator's decision on the PRD. Once approved: product-agent advances to "
                           "assessment and mentions @architect-agent.",
    ("any", "assessment"): "architect-agent: assess the demand, advance to trd_draft.",
    ("any", "trd_draft"): "architect-agent: save trd and trd_agent; advance to trd_review; ask the operator.",
    ("any", "trd_review"): "Waiting for the operator's decision on the TRD. Once approved: architect-agent advances "
                           "to planning and mentions @planner-agent.",
    ("any", "planning"): "planner-agent: create epics/tasks/subtasks with criteria; advance to plan_review; mention "
                         "@architect-agent.",
    ("any", "plan_review"): "architect-agent: review the plan; advance to execution; mention @developer-agent.",
    ("any", "execution"): "Cards flow dev -> security -> qa -> validation -> done with evidence at each step. When "
                          "every task is done, advance the phase.",
    ("any", "validation"): "architect-agent and product-agent validate; then advance to ready_for_merge.",
    ("any", "ready_for_merge"): "manager-agent: verify claims, record learning opportunities "
                                 "(`nusm_add_evidence(kind=\"learning_opportunities\")`) and publish the cycle report.",
}


def next_step(track: str | None, phase: str) -> str:
    kind = "lean" if track == "lean" else "full"
    return NEXT_STEP.get((kind, phase)) or NEXT_STEP.get(("any", phase)) or ""


def build(store: Store, demand_id: str, agent: str, card_id: str | None = None, profile_text: str = "",
          recent_limit: int = 20) -> dict:
    c = store.conn
    packet: dict = {"fixed": {"profile": profile_text, "honesty": HONESTY_RULES}}

    project = {}
    for kind in ("prd_agent", "trd_agent", "summary"):
        row = c.execute("SELECT version, sha256, content FROM documents WHERE demand_id=? AND kind=? "
                        "ORDER BY version DESC LIMIT 1", (demand_id, kind)).fetchone()
        if row:
            project[kind] = {"version": row["version"], "sha256": row["sha256"],
                             "excerpt": row["content"][:PROJECT_DOC_CHARS]}
    d = c.execute("SELECT title, phase, track, branch FROM demands WHERE id=?", (demand_id,)).fetchone()
    project["demand"] = dict(d) if d else {}
    if d:
        project["next_step"] = next_step(d["track"], d["phase"])
        gates = {}
        for gate in ("summary", "prd", "trd"):
            doc = c.execute("SELECT max(version) FROM documents WHERE demand_id=? AND kind=?", (demand_id, gate)).fetchone()[0]
            dec = c.execute("SELECT verdict, doc_version FROM decisions WHERE demand_id=? AND gate=? "
                            "ORDER BY created_at DESC LIMIT 1", (demand_id, gate)).fetchone()
            if doc or dec:
                ok = bool(dec and doc and dec["verdict"] in ("approved", "approved_with_condition")
                          and dec["doc_version"] == doc)
                gates[gate] = ("APPROVED by the operator" if ok else
                               f"NOT approved (document v{doc or '-'}, decision: {dec['verdict'] if dec else 'none'})")
        project["gates"] = gates or "no gate documents yet"
    all_cards = [
        {**{k: r[k] for k in ("id", "title", "level", "column_name", "assignee", "complexity", "impact", "risk",
                              "justification", "parent_id")},
         "is_evaluation": bool(r["is_evaluation"])}
        for r in c.execute("SELECT id, title, level, column_name, assignee, complexity, impact, risk, justification, "
                           "is_evaluation, parent_id FROM cards WHERE demand_id=? ORDER BY created_at, id",
                           (demand_id,)).fetchall()
    ]
    # Filter out planned cards that have unsatisfied dependencies (dep card not yet done).
    blocked_by_dep = {
        row[0] for row in c.execute(
            "SELECT cd.card_id FROM card_deps cd "
            "JOIN cards dep ON dep.id = cd.depends_on "
            "WHERE dep.demand_id=? AND dep.column_name != 'done'",
            (demand_id,)).fetchall()
    }
    project["cards"] = [
        card for card in all_cards
        if not (card["column_name"] == "planned" and card["id"] in blocked_by_dep)
    ]
    prow = c.execute("SELECT project_id FROM demands WHERE id=?", (demand_id,)).fetchone()
    if prow:
        rules = c.execute(
            "SELECT rule_id, text, source, demand_id, updated_at FROM atlas_rules "
            "WHERE project_id=? ORDER BY rule_id", (prow["project_id"],)).fetchall()
        tech = c.execute(
            "SELECT name, kind, deps, last_seen_sha, demand_id, updated_at FROM atlas_tech "
            "WHERE project_id=? ORDER BY name", (prow["project_id"],)).fetchall()
        if rules or tech:
            project["atlas"] = {
                "atlas_rules": [{**dict(r), "rule_id": mask(str(r["rule_id"])),
                                 "text": mask(str(r["text"])), "source": mask(str(r["source"]))}
                                for r in rules],
                "atlas_tech": [{**dict(r), "name": mask(str(r["name"])), "kind": mask(str(r["kind"])),
                                "deps": [mask(str(d)) for d in _deps(r["deps"])]} for r in tech],
            }
    tm = c.execute("SELECT version, content, sha256, author, created_at FROM threat_models "
                   "WHERE demand_id=? ORDER BY version DESC LIMIT 1", (demand_id,)).fetchone()
    if tm:
        try:
            entries = json.loads(tm["content"])
        except (TypeError, ValueError):
            entries = []
        project["threat_model"] = {
            "version": tm["version"], "sha256": tm["sha256"], "author": tm["author"],
            "entries": mask_obj(entries) if isinstance(entries, list) else [],
        }
    project["security_policy"] = {s: security.SEVERITY_POLICY[s] for s in security.SEVERITIES}
    packet["project"] = project

    # Skills: inject content of skills matching the agent's role and card type
    card_type = "task"
    if card_id:
        _card_row = c.execute("SELECT level FROM cards WHERE id=?", (card_id,)).fetchone()
        if _card_row:
            card_type = _card_row["level"]
    project["skills"] = _route_skills(agent, card_type)

    task: dict = {}
    if card_id:
        card = c.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()
        if card:
            task["card"] = {**{k: card[k] for k in ("id", "level", "title", "column_name", "assignee", "complexity",
                                                    "impact", "risk", "risk_dimension", "justification")},
                            "is_evaluation": bool(card["is_evaluation"])}
            if card["parent_id"]:
                parent = c.execute("SELECT title FROM cards WHERE id=?", (card["parent_id"],)).fetchone()
                task["parent_title"] = parent[0] if parent else None
            task["criteria"] = [dict(r) for r in c.execute(
                "SELECT id, source, text, status FROM criteria WHERE card_id=? ORDER BY updated_at", (card_id,))]
            findings = c.execute(
                "SELECT id, kind, severity, status, location, detail, acceptance_by, acceptance_note, "
                "evidence_id, created_by, created_at, updated_at FROM security_findings "
                "WHERE demand_id=? AND (card_id=? OR card_id IS NULL) ORDER BY created_at, id",
                (demand_id, card_id)).fetchall()
            task["security_findings"] = [mask_obj(dict(r)) for r in findings]
    task["conditions"] = [r[0] for r in c.execute(
        "SELECT condition FROM decisions WHERE demand_id=? AND verdict='approved_with_condition' ORDER BY created_at",
        (demand_id,))]
    packet["task"] = task

    rows = c.execute("SELECT id, author, kind, text, mentions, created_at FROM messages WHERE demand_id=? "
                     "ORDER BY id DESC", (demand_id,)).fetchall()
    recent = []
    for r in rows:
        mentions = json.loads(r["mentions"] or "[]")
        if agent in mentions or r["kind"] in ("operator", "system") or r["author"] == agent:
            recent.append({"id": r["id"], "author": r["author"], "kind": r["kind"], "text": r["text"]})
        if len(recent) >= recent_limit:
            break
    packet["recent"] = list(reversed(recent))
    packet["refs"] = [dict(r) for r in c.execute(
        "SELECT id, kind, commit_sha, truncated FROM evidence WHERE card_id=? ORDER BY created_at", (card_id,))] \
        if card_id else []
    return packet


def render(packet: dict) -> str:
    out = ["# Fixed", packet["fixed"]["profile"], "", packet["fixed"]["honesty"], "", "# Project"]
    for k, v in packet["project"].items():
        out.append(f"## {k}")
        out.append(json.dumps(v, ensure_ascii=False, indent=2) if not isinstance(v, str) else v)
    out += ["", "# Task", json.dumps(packet["task"], ensure_ascii=False, indent=2), "", "# Recent thread"]
    for m in packet["recent"]:
        out.append(f"- [{m['id']}] {m['author']} ({m['kind']}): {m['text']}")
    out += ["", "# Evidence refs (fetch content on demand)"]
    for r in packet["refs"]:
        out.append(f"- {r['id']} {r['kind']}" + (f" commit={r['commit_sha']}" if r["commit_sha"] else "")
                   + (" TRUNCATED" if r["truncated"] else ""))
    return "\n".join(out)
