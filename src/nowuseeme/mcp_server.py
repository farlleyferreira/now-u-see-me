"""Stdlib-only MCP server (stdio, newline-delimited JSON-RPC 2.0)."""
from __future__ import annotations

import json
import os
import sys
import traceback

from . import __version__, claims, context, docs_export, report, security
from .service import Refused, Service

S = {"type": "string"}
I = {"type": "integer"}


def _obj(required, **props):
    return {"type": "object", "properties": props, "required": list(required)}


TOOLS = {
    "nusm_register_project": ("Register a project (repository root) and return its id.",
                              _obj(["name", "root"], name=S, root=S)),
    "nusm_open_demand": ("Open a new demand in a project. Starts at the interview phase.",
                         _obj(["project_id", "title"], project_id=S, title=S, author=S)),
    "nusm_post": ("Post a message to the demand thread. Mention the next agent with @name-agent to hand off.",
                  _obj(["demand_id", "author", "text"], demand_id=S, author=S, text=S,
                       kind={"type": "string", "enum": ["message", "consult", "intervention", "handoff", "system"]})),
    "nusm_read_thread": ("Read the latest messages of a demand thread (oldest first).",
                         _obj(["demand_id"], demand_id=S, limit=I)),
    "nusm_set_track": ("Set the demand track during the interview: lean, standard or reinforced. Data or security "
                       "risk forces at least standard.",
                       _obj(["demand_id", "track", "actor", "reason"], demand_id=S, actor=S, reason=S,
                            track={"type": "string", "enum": ["lean", "standard", "reinforced"]},
                            risk_flags={"type": "array", "items": S})),
    "nusm_save_document": ("Save a new version of a document (prd, prd_agent, trd, trd_agent, threat, threat_agent, "
                           "atlas_rules, atlas_tech, summary).", _obj(["demand_id", "kind", "content", "author"],
                                                                      demand_id=S, kind=S, content=S, author=S)),
    "nusm_save_atlas": ("Save/update the project's atlas stored per project (reused across demands) and "
                       "saved as the demand's atlas document. kind=atlas_rules entries: {id|rule_id, text, "
                       "source?}; kind=atlas_tech entries: {name, kind, deps? (list of strings), "
                       "last_seen_sha?}. Exported as Markdown+HTML via nusm_export_documents.",
                       _obj(["demand_id", "kind", "entries", "author"], demand_id=S, author=S,
                            kind={"type": "string", "enum": ["atlas_rules", "atlas_tech"]},
                            entries={"type": "array", "items": {"type": "object"}})),
    "nusm_decide": ("Record the operator's decision on a gate (prd, trd, summary). actor=operator must cite the "
                    "operator message id that contains the decision; refused otherwise.",
                    _obj(["demand_id", "gate", "verdict", "actor"], demand_id=S, gate=S, actor=S, message_id=I,
                         condition=S, reason=S,
                         verdict={"type": "string", "enum": ["approved", "rejected", "approved_with_condition"]})),
    "nusm_advance_phase": ("Advance the demand to its next phase. Refused while a gate is pending or tasks are open.",
                           _obj(["demand_id", "actor"], demand_id=S, actor=S)),
    "nusm_create_card": ("Create an epic, task or subtask. Tasks require complexity/impact/risk and a non-blank "
                         "justification (high impact always needs one); subtasks have no score. Tasks assigned to "
                         "scout-agent must set is_evaluation=true, and is_evaluation requires level=task with "
                         "assignee=scout-agent.",
                         _obj(["demand_id", "level", "title"], demand_id=S, title=S, parent_id=S, assignee=S,
                              complexity=S, impact=S, risk=S, risk_dimension=S, justification=S,
                              is_evaluation={"type": "boolean", "description": "Evaluation task; requires assignee "
                                                                            "scout-agent, and scout-agent tasks must set it."},
                              level={"type": "string", "enum": ["epic", "task", "subtask"]})),
    "nusm_move_card": ("Move a card one column: planned→dev→security→qa→validation→done, or back to dev from "
                       "security/qa. Evidence rules are enforced. Evaluation cards (is_evaluation) move only "
                       "planned→done, only by scout-agent, in any open phase.",
                       _obj(["card_id", "to_column", "actor"], card_id=S, to_column=S, actor=S, reason=S)),
    "nusm_add_criterion": ("Add an acceptance criterion traced to the PRD or TRD (product, architect, planner, qa "
                           "or manager).",
                           _obj(["demand_id", "source", "text", "actor"], demand_id=S, text=S, card_id=S, actor=S,
                                source={"type": "string", "enum": ["prd", "trd"]})),
    "nusm_set_criterion": ("Set a criterion to verified/failed/open; verified requires an evidence id.",
                           _obj(["criterion_id", "status", "actor"], criterion_id=S, evidence_id=S, actor=S,
                                status={"type": "string", "enum": ["open", "verified", "failed"]})),
    "nusm_add_evidence": ("Store evidence (commit, test_result, security_scan, finding_blocking, finding_resolved, "
                          "architect_validation, product_validation, learning_opportunities, log...). "
                          "learning_opportunities (manager-agent, end of cycle): content is a JSON object "
                          "{went_well: [..], went_badly: [..], recommendations: [..]} in pt-BR; `content` is "
                          "accepted as an alias for `data`.",
                          _obj(["demand_id", "kind", "author"], demand_id=S, kind=S, data=S, content=S, card_id=S,
                               commit_sha=S, author=S)),
    "nusm_add_claim": ("Register a factual claim with its evidence reference (kind: file_line, commit, test, "
                       "criterion, other).", _obj(["demand_id", "agent", "claim", "kind", "ref"], demand_id=S,
                                                  agent=S, claim=S, kind=S, ref=S)),
    "nusm_verify_claims": ("Verify registered claims mechanically against the repository.",
                           _obj(["demand_id"], demand_id=S)),
    "nusm_context": ("Get the context packet for an agent (and optionally a card). Project cards are always listed "
                     "under project.cards (including is_evaluation) so the manager can inspect the whole plan.",
                     _obj(["demand_id", "agent"], demand_id=S, agent=S, card_id=S)),
    "nusm_export_documents": ("Export human documents into the project (docs/now-u-see-me/<demand>/) and import edits.",
                              _obj(["demand_id"], demand_id=S)),
    "nusm_report": ("Compute the cycle report for a demand (numbers from the database).",
                    _obj(["demand_id"], demand_id=S)),
    "nusm_delete": ("Delete a demand and all its data, on the manager's execution of an operator order. "
                    "manager-agent only; requires the id of the operator message that ordered the deletion.",
                    _obj(["demand_id", "actor", "order_message_id"],
                         demand_id=S, actor=S, order_message_id=I)),
    "nusm_restart_phase": ("Roll back the demand to its previous phase (phase rollback for operator corrections). "
                           "manager-agent only; open demands only. Writes a journal entry "
                           "{type:restart_phase, from, actor, ts}.",
                           _obj(["demand_id", "actor"], demand_id=S, actor=S)),
    "nusm_add_card_dep": ("Register a dependency between two cards in the same demand. The card_id card will not "
                          "appear in context.cards (planned) until depends_on is done. Cycle detection is enforced.",
                          _obj(["card_id", "depends_on"], card_id=S, depends_on=S)),
    "nusm_save_threat_model": ("Save a versioned STRIDE-lite threat model (stores a row in threat_models and saves "
                               "the pt-BR document kind=threat). entries: {category: spoofing|tampering|repudiation|"
                               "information_disclosure|denial_of_service|elevation_of_privilege, threat, mitigation, "
                               "severity: critical|high|medium|low, boundary?, acceptance?, accepted_by?}. "
                               "Secret-shaped values are masked before storage.",
                               _obj(["demand_id", "entries"], demand_id=S, author=S,
                                    entries={"type": "array", "items": {"type": "object"}})),
    "nusm_add_security_finding": ("Record a security finding (security-agent only). detail/location are masked "
                                  "before storage. Open critical/high findings block security -> qa; medium/low are "
                                  "suggestions or require a registered acceptance.",
                                  _obj(["demand_id", "kind", "severity", "detail", "actor"],
                                       demand_id=S, card_id=S, location=S, detail=S, actor=S,
                                       kind={"type": "string", "enum": list(security.FINDING_KINDS)},
                                       severity={"type": "string", "enum": list(security.SEVERITIES)})),
    "nusm_triage_finding": ("Triage a security/secret finding. status=open|resolved|false_positive|accepted|redacted. "
                            "resolved requires evidence_id; accepted (owner acceptance) requires accepted_by and "
                            "note, and critical/high findings may only be accepted by actor=operator "
                            "(otherwise operator_required); secret findings triage with redacted/false_positive/accepted.",
                            _obj(["finding_id", "status", "actor"], finding_id=S, actor=S, accepted_by=S, note=S,
                                 evidence_id=S,
                                 status={"type": "string", "enum": list(security.FINDING_STATUSES)})),
    "nusm_unlock_card": ("Audited unlock of a blocked card (operator or manager-agent; limit of 3 audited "
                         "touches per card; every unlock is written to card_audits).",
                         _obj(["card_id", "actor"], card_id=S, actor=S, reason=S)),
    "nusm_retry_card": ("Audited retry of a stuck card (operator or manager-agent): clears blocked, returns "
                        "security/qa/validation cards to dev (reopening criteria) and resets stuck dispatcher "
                        "items. Every retry is written to card_audits.",
                        _obj(["card_id", "actor"], card_id=S, actor=S, reason=S)),
    "nusm_verify_card": ("Audited artifact verification for a stuck card (read-only on the card; writes a "
                         "card_audits verify row). Returns criteria, fresh evidence, dispatcher state, problems.",
                         _obj(["card_id", "actor"], card_id=S, actor=S)),
}


def _project_root(svc: Service, demand_id: str):
    from pathlib import Path
    row = svc.store.conn.execute("SELECT p.root FROM demands d JOIN projects p ON p.id=d.project_id WHERE d.id=?",
                                 (demand_id,)).fetchone()
    if row is None:
        raise Refused("unknown_demand", demand_id)
    return Path(row[0])


def call(svc: Service, name: str, a: dict):
    if name == "nusm_register_project":
        return {"project_id": svc.register_project(a["name"], a["root"])}
    if name == "nusm_open_demand":
        return {"demand_id": svc.open_demand(a["project_id"], a["title"], a.get("author", "product-agent"))}
    if name == "nusm_post":
        return {"message_id": svc.post(a["demand_id"], a["author"], a["text"], a.get("kind", "message"))}
    if name == "nusm_read_thread":
        rows = svc.store.conn.execute("SELECT id, author, kind, text FROM messages WHERE demand_id=? ORDER BY id DESC "
                                      "LIMIT ?", (a["demand_id"], int(a.get("limit", 30)))).fetchall()
        return {"messages": [dict(r) for r in reversed(rows)]}
    if name == "nusm_set_track":
        svc.set_track(a["demand_id"], a["track"], a["actor"], a["reason"], set(a.get("risk_flags") or []))
        return {"track": a["track"]}
    if name == "nusm_save_document":
        return {"version": svc.save_document(a["demand_id"], a["kind"], a["content"], a["author"])}
    if name == "nusm_save_atlas":
        return svc.save_atlas(a["demand_id"], a["kind"], a["entries"], a.get("author", "scout-agent"))
    if name == "nusm_decide":
        return {"decision_id": svc.decide(a["demand_id"], a["gate"], a["verdict"], a["actor"], a.get("message_id"),
                                          a.get("condition"), a.get("reason"))}
    if name == "nusm_advance_phase":
        return {"phase": svc.advance_phase(a["demand_id"], a["actor"])}
    if name == "nusm_create_card":
        keys = ("parent_id", "assignee", "complexity", "impact", "risk", "risk_dimension", "justification", "is_evaluation")
        return {"card_id": svc.create_card(a["demand_id"], a["level"], a["title"], **{k: a[k] for k in keys if k in a})}
    if name == "nusm_move_card":
        svc.move_card(a["card_id"], a["to_column"], a["actor"], a.get("reason"))
        return {"column": a["to_column"]}
    if name == "nusm_add_criterion":
        return {"criterion_id": svc.add_criterion(a["demand_id"], a["source"], a["text"], a.get("card_id"),
                                                  actor=a.get("actor"))}
    if name == "nusm_set_criterion":
        svc.set_criterion(a["criterion_id"], a["status"], a.get("evidence_id"), a["actor"])
        return {"status": a["status"]}
    if name == "nusm_add_evidence":
        data = a.get("data") if a.get("data") is not None else a.get("content")
        if data is None:
            raise KeyError("data")
        return {"evidence_id": svc.add_evidence(a["demand_id"], a["kind"], data, a.get("card_id"),
                                                a.get("commit_sha"), a.get("author"))}
    if name == "nusm_add_claim":
        return {"claim_id": svc.add_claim(a["demand_id"], a["agent"], a["claim"], a["kind"], a["ref"])}
    if name == "nusm_verify_claims":
        return claims.verify(svc.store, a["demand_id"], _project_root(svc, a["demand_id"]))
    if name == "nusm_context":
        return {"packet": context.render(context.build(svc.store, a["demand_id"], a["agent"], a.get("card_id")))}
    if name == "nusm_export_documents":
        root = _project_root(svc, a["demand_id"])
        notes = docs_export.scan_edits(svc.store, a["demand_id"], root, svc)
        files = docs_export.export(svc.store, a["demand_id"], root)
        return {"imported": notes, "exported": [str(f) for f in files]}
    if name == "nusm_report":
        return {"markdown": report.render_markdown(report.compute(svc.store, a["demand_id"]))}
    if name == "nusm_delete":
        return {"deleted_rows": svc.delete({"demand_id": a["demand_id"]}, a["actor"], a.get("order_message_id"))}
    if name == "nusm_restart_phase":
        return {"phase": svc.restart_phase(a["demand_id"], a["actor"])}
    if name == "nusm_add_card_dep":
        svc.add_card_dep(a["card_id"], a["depends_on"])
        return {"card_id": a["card_id"], "depends_on": a["depends_on"]}
    if name == "nusm_save_threat_model":
        return svc.save_threat_model(a["demand_id"], a["entries"], a.get("author", "security-agent"))
    if name == "nusm_add_security_finding":
        return {"finding_id": svc.add_security_finding(
            a["demand_id"], a["kind"], a["severity"], a["detail"], a["actor"],
            a.get("card_id"), a.get("location"))}
    if name == "nusm_triage_finding":
        return svc.triage_finding(a["finding_id"], a["status"], a["actor"], a.get("accepted_by"),
                                  a.get("note"), a.get("evidence_id"))
    if name == "nusm_unlock_card":
        return {"card_id": a["card_id"], "blocked": False,
                "audit_id": svc.unlock_card(a["card_id"], a["actor"], a.get("reason"))}
    if name == "nusm_retry_card":
        return {"card_id": a["card_id"], **svc.retry_card(a["card_id"], a["actor"], a.get("reason"))}
    if name == "nusm_verify_card":
        return svc.verify_card(a["card_id"], a["actor"])
    raise KeyError(name)


def handle(svc: Service, req: dict):
    method = req.get("method")
    if method == "initialize":
        return {"protocolVersion": (req.get("params") or {}).get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "nowuseeme", "version": __version__}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d, "inputSchema": s} for n, (d, s) in TOOLS.items()]}
    if method == "tools/call":
        p = req.get("params") or {}
        name, args = p.get("name"), p.get("arguments") or {}
        if name not in TOOLS:
            return {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True}
        try:
            out = call(svc, name, args)
        except Refused as exc:
            return {"content": [{"type": "text", "text": f"REFUSED({exc.code}): {exc.reason}"}], "isError": True}
        except KeyError as exc:
            return {"content": [{"type": "text", "text": f"missing argument: {exc}"}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]}
    return None


def serve(svc: Service, stdin=None, stdout=None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if "id" not in req:
            continue
        try:
            result = handle(svc, req)
            resp = ({"jsonrpc": "2.0", "id": req["id"], "result": result} if result is not None else
                    {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32601, "message": "method not found"}})
        except Exception as exc:  # never crash the server; never leak a stack trace to the client
            if os.environ.get("NUSM_DEBUG"):
                traceback.print_exc(file=sys.stderr)
            resp = {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32000, "message": type(exc).__name__}}
        stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        stdout.flush()
