"""Domain service: every mutation is journaled and every rule is enforced here, by code."""
from __future__ import annotations

import hashlib
import json
import os
import re
import zlib
from collections.abc import Callable

from . import docs_export, journal, report, security
from .apply import ApplyError, TransientError
from .flow import Flow
from .redact import mask
from .store import Store, is_kit_root, new_id, now

DEFAULT_EVIDENCE_MAX = 5 * 1024 * 1024
TRUNC_MARK = b"\n...[truncated by Now U See Me]...\n"
_MENTION = re.compile(r"@([a-z]+(?:-[a-z]+)*-agent)\b")
APPROVED = ("approved", "approved_with_condition")
VERDICTS = ("approved", "rejected", "approved_with_condition")
DEMAND_TABLES = ("dispatcher_items", "card_audits", "messages", "decisions", "documents", "cards", "criteria",
                 "transitions", "evidence", "runs", "claims", "cycle_snapshots", "threat_models", "security_findings",
                 "notifications")
MESSAGE_KINDS = ("message", "consult", "intervention", "handoff", "system")
LEVELS = ("epic", "task", "subtask")
SCORES = (None, "low", "medium", "high")
CRITERION_STATUS = ("open", "verified", "failed")
CRITERION_SOURCES = ("prd", "trd")
CLAIM_KINDS = ("file_line", "commit", "test", "criterion", "other")
# The operator's message must actually say yes (en / pt / es). Rejections need no wording: refusing is safe.
_APPROVAL_WORDS = re.compile(
    r"(?i)\b(approv\w*|aprov\w*|ok|okay|sim|yes|lgtm|go ahead|pode seguir|pode prosseguir|segue|seguir|"
    r"de acordo|concordo|fechado|manda ver|adelante|s[ií] ?,? ?aprobado|aprobad\w*)\b")

# FINDING-QA-DONE-PRE: who may add acceptance criteria and who may advance a phase. Builders (developer, security)
# and observers (scout, data) never do either; QA adds the criteria its verification needs.
CRITERION_AUTHORS = {"product-agent", "architect-agent", "planner-agent", "qa-agent", "manager-agent", "operator"}
PHASE_ADVANCERS = {"product-agent", "architect-agent", "planner-agent", "manager-agent", "operator",
                   "assistant-proxy"}

# Who may record which evidence, and who may move a card out of each column.
EVIDENCE_ROLES = {
    "commit": {"developer-agent"},
    "security_scan": {"security-agent"}, "finding_blocking": {"security-agent"}, "finding_resolved": {"security-agent"},
    "test_result": {"qa-agent"},
    "architect_validation": {"architect-agent"},
    "product_validation": {"product-agent"},
    "learning_opportunities": {"manager-agent"},
}
MOVE_ROLES = {
    ("planned", "dev"): {"developer-agent", "manager-agent", "operator"},
    ("dev", "security"): {"developer-agent"},
    ("security", "qa"): {"security-agent"},
    ("security", "dev"): {"security-agent"},
    ("qa", "validation"): {"qa-agent"},
    ("qa", "dev"): {"qa-agent"},
    ("validation", "done"): {"product-agent", "architect-agent", "manager-agent", "operator"},
}


WORK_PHASES = ("execution", "validation")
# Card-bound agents work only on a card in their own column, during execution.
# Exception: qa-agent gets a criterion-closing turn on a done card when it still has an open criterion.
CARD_AGENT_COLUMNS = {"developer-agent": ("planned", "dev"), "security-agent": ("security",), "qa-agent": ("qa",)}
# Audited touches (unlock/retry) allowed per card (#79).
CARD_TOUCH_LIMIT = 3


class Refused(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


ATLAS_MAX_ENTRIES = 500
ATLAS_MAX_TEXT = 2000


def _one_line(text: str) -> str:
    """FINDING-L15: atlas values are single-line, so they cannot inject Markdown structure."""
    return " ".join(str(text).split())


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


class Service:
    def __init__(self, store: Store, flow: Flow, proxy_mode: "Callable[[], bool] | bool" = False,
                 global_wip_limit: int = 10):
        self.store = store
        self.flow = flow
        self.global_wip_limit = global_wip_limit
        # Accept a bool (backward compat) or a zero-arg callable (live re-read at decision time).
        if isinstance(proxy_mode, bool):
            self._proxy_mode_fn: Callable[[], bool] = lambda v=proxy_mode: v
        else:
            self._proxy_mode_fn = proxy_mode

    @property
    def proxy_mode(self) -> bool:
        return self._proxy_mode_fn()

    @proxy_mode.setter
    def proxy_mode(self, value: "Callable[[], bool] | bool") -> None:
        if isinstance(value, bool):
            self._proxy_mode_fn = lambda v=value: v
        else:
            self._proxy_mode_fn = value

    # ---- helpers -------------------------------------------------------------------------
    def _one(self, sql, args=()):
        return self.store.conn.execute(sql, args).fetchone()

    def _commit(self, kind, ops):
        try:
            return journal.commit(self.store, kind, ops)
        except journal.Conflict as exc:
            raise Refused("conflict", f"another write got there first ({exc}); re-read and retry") from exc
        except TransientError as exc:
            raise Refused("busy", f"database busy; the write is journaled and will be applied later ({exc})") from exc
        except ApplyError as exc:
            raise Refused("invalid", str(exc)) from exc

    def _demand(self, demand_id):
        row = self._one("SELECT * FROM demands WHERE id=?", (demand_id,))
        if row is None:
            raise Refused("unknown_demand", f"no demand {demand_id}")
        return row

    def _card(self, card_id):
        row = self._one("SELECT * FROM cards WHERE id=?", (card_id,))
        if row is None:
            raise Refused("unknown_card", f"no card {card_id}")
        return row

    @staticmethod
    def _choice(name, value, allowed):
        if value not in allowed:
            raise Refused("invalid", f"{name} must be one of {[a for a in allowed if a]}, got {value!r}")

    @staticmethod
    def _ins(table, row):
        return {"op": "insert", "table": table, "row": row}

    # ---- projects, demands, thread ---------------------------------------------------------
    def register_project(self, name: str, root: str) -> str:
        # Refuse test-home roots on the real (non-overridden) data directory to prevent
        # agents from accidentally polluting real data while probing behaviour.
        import os
        from . import paths as _paths
        if os.environ.get("NUSM_HOME") is None:
            # running against the real default data dir
            from pathlib import Path
            root_path = Path(root)
            if root_path.name.startswith("nusm-test-"):
                raise Refused(
                    "sandbox_required",
                    f"root {root!r} looks like a sandbox test-home (nusm-test-*). "
                    "Use sandbox.SandboxHome() or `now-u-see-me sandbox -- <cmd>` "
                    "to probe behaviour in a disposable database; never call "
                    "nusm_register_project on the real data directory with a test root.",
                )
        existing = self._one("SELECT id FROM projects WHERE root=?", (root,))
        if existing:
            return existing[0]
        pid = new_id("prj")
        self._commit("project", [self._ins("projects", {"id": pid, "name": name, "root": root, "created_at": now()})])
        return pid

    def open_demand(self, project_id: str, title: str, author: str) -> str:
        project = self._one("SELECT root FROM projects WHERE id=?", (project_id,))
        if not project:
            raise Refused("unknown_project", project_id)
        did = new_id("dem")
        t = now()
        self._commit("demand", [
            self._ins("demands", {"id": did, "project_id": project_id, "title": mask(title), "phase": "interview",
                                  "status": "open", "branch": f"nusm/{did}", "created_at": t,
                                  "is_kit_cycle": 1 if is_kit_root(project["root"]) else 0}),
            self._ins("transitions", {"demand_id": did, "from_state": None, "to_state": "interview",
                                      "actor": author, "created_at": t}),
        ])
        return did

    def post(self, demand_id, author, text, kind="message", mentions=None, session_id=None) -> int:
        if kind == "operator" or author == "operator":
            raise Refused("not_operator", "operator messages are captured by the runtime hook only")
        self._choice("kind", kind, MESSAGE_KINDS)
        if demand_id is not None:
            self._demand(demand_id)
        text = mask(_norm(text))
        if mentions is None:
            mentions = sorted(set(_MENTION.findall(text)))
        res = self._commit("message", [self._ins("messages", {
            "demand_id": demand_id, "author": author, "kind": kind, "text": text,
            "mentions": json.dumps(mentions), "session_id": session_id, "created_at": now()})])
        return res["rowids"][0]

    def record_operator_message(self, text, session_id, demand_id=None) -> int:
        text = mask(_norm(text))
        res = self._commit("message", [self._ins("messages", {
            "demand_id": demand_id, "author": "operator", "kind": "operator", "text": text,
            "mentions": json.dumps(sorted(set(_MENTION.findall(text)))), "session_id": session_id,
            "created_at": now()})])
        return res["rowids"][0]

    # ---- track and documents ---------------------------------------------------------------
    def set_track(self, demand_id, track, actor, reason, risk_flags: set) -> None:
        d = self._demand(demand_id)
        if track not in self.flow.tracks:
            raise Refused("invalid", f"unknown track {track!r}")
        if d["phase"] != "interview":
            raise Refused("track_locked", "the track can only be set during the interview")
        flags = set(json.loads(d["risk_flags"] or "[]")) | set(risk_flags or ())  # sticky: flags never go away
        floor = set(self.flow.track_floor_risks) & flags
        if track == "lean" and floor:
            raise Refused("track_floor", f"risk {sorted(floor)} requires at least the standard track")
        self._commit("track", [
            {"op": "update", "table": "demands", "set": {"track": track, "risk_flags": json.dumps(sorted(flags))},
             "where": {"id": demand_id}},
            self._ins("messages", {"demand_id": demand_id, "author": actor, "kind": "system",
                                   "text": mask(f"track set to {track} (risk flags: {sorted(flags) or 'none'}): {reason}"),
                                   "mentions": "[]", "created_at": now()})])

    def save_document(self, demand_id, kind, content, author) -> int:
        d = self._demand(demand_id)
        if d["status"] != "open":
            raise Refused("closed", f"demand is {d['status']}")
        content = mask(_norm(content))  # hash what is stored, so exports compare cleanly
        row = self._one("SELECT max(version) FROM documents WHERE demand_id=? AND kind=?", (demand_id, kind))
        version = (row[0] or 0) + 1
        self._commit("document", [self._ins("documents", {
            "demand_id": demand_id, "kind": kind, "version": version, "content": content,
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(), "author": author, "created_at": now()})])
        return version

    def _atlas_normalize(self, kind, entries):
        if not isinstance(entries, list) or not entries:
            raise Refused("invalid", "entries must be a non-empty list")
        if len(entries) > ATLAS_MAX_ENTRIES:  # FINDING-L17/L29: bounded input and diagrams
            raise Refused("invalid", f"at most {ATLAS_MAX_ENTRIES} atlas entries per call")
        normalized = {}
        for i, item in enumerate(entries):
            if isinstance(item, dict):
                item = {k: (_one_line(v)[:ATLAS_MAX_TEXT] if isinstance(v, str) else v) for k, v in item.items()}
                if isinstance(item.get("deps"), list):
                    item["deps"] = [_one_line(x)[:200] if isinstance(x, str) else x for x in item["deps"][:100]]
            if not isinstance(item, dict):
                raise Refused("invalid", f"entry {i} must be an object")
            if kind == "atlas_rules":
                # FINDING-M16 (AC-12): mask secret-shaped values before they reach atlas_rules/documents/context.
                text = mask(str(item.get("text") or "").strip())
                if not text:
                    raise Refused("invalid", f"entry {i} needs a non-empty text")
                rule_id = mask(str(item.get("rule_id") or item.get("id") or "").strip())
                if not rule_id:
                    rule_id = "rul_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
                source = mask(str(item.get("source") or "").strip())
                normalized[rule_id] = {"text": text, "source": source}
            else:
                name = mask(str(item.get("name") or "").strip())
                if not name:
                    raise Refused("invalid", f"entry {i} needs a non-empty name")
                ckind = mask(str(item.get("kind") or "").strip())
                if not ckind:
                    raise Refused("invalid", f"entry {i} needs a non-empty kind")
                deps = item.get("deps")
                if deps is None:
                    deps = []
                if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
                    raise Refused("invalid", f"entry {i} deps must be a list of strings")
                deps = [mask(d) for d in deps]
                sha = item.get("last_seen_sha")
                sha = str(sha).strip() if sha else None
                normalized[name] = {"kind": ckind, "deps": json.dumps(deps, ensure_ascii=False),
                                    "last_seen_sha": sha}
        return normalized

    def save_atlas(self, demand_id, kind, entries, author="scout-agent"):
        """Upsert structured entries into the project's atlas (atlas_rules or atlas_tech) and
        save the rendered pt-BR Markdown as the demand's latest atlas document."""
        d = self._demand(demand_id)
        if d["status"] != "open":
            raise Refused("closed", f"demand is {d['status']}")
        if kind not in ("atlas_rules", "atlas_tech"):
            raise Refused("invalid", "kind must be atlas_rules or atlas_tech")
        project_id = d["project_id"]
        normalized = self._atlas_normalize(kind, entries)
        table = kind
        id_col = "rule_id" if kind == "atlas_rules" else "name"
        existing_rows = self.store.conn.execute(
            f"SELECT * FROM {table} WHERE project_id=?", (project_id,)).fetchall()
        existing = {r[id_col]: dict(r) for r in existing_rows}
        ts = now()
        ops = []
        added = updated = 0
        for key, fields in normalized.items():
            if key in existing:
                set_fields = dict(fields)
                if kind == "atlas_tech" and fields.get("last_seen_sha") is None:
                    set_fields["last_seen_sha"] = existing[key].get("last_seen_sha")
                ops.append({"op": "update", "table": table,
                            "set": {**set_fields, "demand_id": demand_id, "updated_at": ts},
                            "where": {"project_id": project_id, id_col: key}})
                updated += 1
            else:
                row = {"project_id": project_id, id_col: key, **fields,
                       "demand_id": demand_id, "updated_at": ts}
                ops.append(self._ins(table, row))
                added += 1
        divergences = sorted(set(existing) - set(normalized))
        if ops:
            self._commit("atlas", ops)
        body = docs_export.render_atlas_markdown(self.store, project_id, kind)
        version = self.save_document(demand_id, kind, body, author)
        return {"kind": kind, "version": version, "added": added, "updated": updated,
                "divergences": divergences}

    def save_threat_model(self, demand_id, entries, author="security-agent"):
        """Store a versioned STRIDE-lite threat model and save its pt-BR Markdown as kind=threat."""
        d = self._demand(demand_id)
        if d["status"] != "open":
            raise Refused("closed", f"demand is {d['status']}")
        try:
            normalized = security.normalize_threat_entries(entries)
        except ValueError as exc:
            raise Refused("invalid", str(exc)) from exc
        content = json.dumps(normalized, ensure_ascii=False)
        # FINDING-L26: two writers may pick the same next version; retry with a fresh number on conflict.
        version = 0
        for attempt in range(3):
            row = self._one("SELECT coalesce(max(version), 0) FROM threat_models WHERE demand_id=?", (demand_id,))
            version = row[0] + 1
            try:
                self._commit("threat_model", [self._ins("threat_models", {
                    "id": new_id("thm"), "demand_id": demand_id, "version": version, "content": content,
                    "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(), "author": author,
                    "created_at": now()})])
                break
            except Refused as exc:
                if exc.code not in ("conflict", "invalid") or attempt == 2:
                    raise
        body = security.render_threat_model_markdown(normalized, title=d["title"] or "")
        doc_version = self.save_document(demand_id, "threat", body, author)
        counts = {sev: sum(1 for e in normalized if e["severity"] == sev) for sev in security.SEVERITIES}
        return {"version": version, "document_version": doc_version, "threats": len(normalized),
                "severity_counts": counts}

    def add_security_finding(self, demand_id, kind, severity, detail, actor, card_id=None, location=None):
        """Record a structured security finding (masked). Only security-agent records findings."""
        self._demand(demand_id)
        if actor != "security-agent":
            raise Refused("wrong_role", "security findings are recorded by security-agent")
        self._choice("kind", kind, security.FINDING_KINDS)
        self._choice("severity", severity, security.SEVERITIES)
        if card_id is not None and self._card(card_id)["demand_id"] != demand_id:
            raise Refused("invalid", "card belongs to another demand")
        detail = mask(str(detail or "").strip())
        if not detail:
            raise Refused("invalid", "detail is required")
        location = mask(str(location or "").strip()) or None
        fid = new_id("fnd")
        t = now()
        self._commit("finding", [self._ins("security_findings", {
            "id": fid, "demand_id": demand_id, "card_id": card_id, "kind": kind, "severity": severity,
            "status": "open", "location": location, "detail": detail, "acceptance_by": None,
            "acceptance_note": None, "evidence_id": None, "created_by": actor,
            "created_at": t, "updated_at": t})])
        return fid

    def triage_finding(self, finding_id, status, actor, accepted_by=None, note=None, evidence_id=None):
        """Triage a finding. resolved requires evidence; accepted requires accepted_by and note;
        accepting a critical/high finding requires actor=operator (FINDING-M17)."""
        if actor not in security.FINDING_ACTORS:
            raise Refused("wrong_role", f"{actor} cannot triage security findings")
        self._choice("status", status, security.FINDING_STATUSES)
        row = self._one("SELECT * FROM security_findings WHERE id=?", (finding_id,))
        if row is None:
            raise Refused("invalid", f"no finding {finding_id}")
        accepted_by = mask(str(accepted_by or "").strip()) or None
        note = mask(str(note or "").strip()) or None
        if status == "accepted":
            if not accepted_by:
                raise Refused("acceptance_required", "accepted status needs accepted_by (owner)")
            if not note:
                raise Refused("acceptance_required", "accepted status needs a recorded acceptance note")
            if security.severity_blocks(row["severity"]):
                if actor != "operator":
                    raise Refused(
                        "operator_required",
                        f"{row['severity']} finding acceptance requires actor=operator; "
                        f"{actor} cannot accept a blocking finding")
                label = accepted_by.strip().lower()
                if not (label in ("operator", "operador")
                        or label.startswith(("operator ", "operator(", "operator:", "operator-",
                                             "operador ", "operador(", "operador:", "operador-"))):
                    raise Refused(
                        "operator_required",
                        f"{row['severity']} finding acceptance requires accepted_by=operator")
        if status in ("false_positive", "redacted"):
            # FINDING-L28: clearing a finding this way must say why; on a blocking severity the
            # security-agent must also point to evidence (the operator may decide on a note alone).
            if not note:
                raise Refused("note_required", f"{status} status needs a note explaining why")
            if security.severity_blocks(row["severity"]) and actor != "operator" and not evidence_id:
                raise Refused("missing_evidence",
                              f"clearing a {row['severity']} finding as {status} needs evidence (or the operator)")
        if evidence_id:
            ev = self._one("SELECT demand_id, card_id FROM evidence WHERE id=?", (evidence_id,))
            if ev is None or ev["demand_id"] != row["demand_id"]:
                raise Refused("missing_evidence", "the evidence does not exist or belongs to another demand")
            if row["card_id"] and ev["card_id"] and ev["card_id"] != row["card_id"]:
                raise Refused("missing_evidence", "the evidence belongs to another card")
        elif status == "resolved":
            raise Refused("missing_evidence", "resolved status needs evidence")
        self._commit("finding_triage", [{
            "op": "update", "table": "security_findings",
            "set": {"status": status, "acceptance_by": accepted_by, "acceptance_note": note,
                    "evidence_id": evidence_id, "updated_at": now()},
            "where": {"id": finding_id}}])
        return {"finding_id": finding_id, "status": status}

    def latest_document(self, demand_id, kind):
        return self._one("SELECT * FROM documents WHERE demand_id=? AND kind=? ORDER BY version DESC LIMIT 1",
                         (demand_id, kind))

    # ---- gates and phases ------------------------------------------------------------------
    def late_gates(self, demand_id) -> list:
        """Gates of phases the open demand already left without an approval of the gate's latest document.

        This happens when a gate is added to the flow after a demand went through that phase (plan_review was
        switched on while dem_4c45a8fc7d3d was already executing). The operator can still decide them later; they
        never re-block the demand, they only stop being recorded as "not approved" without the operator's word.
        """
        d = self._demand(demand_id)
        if d["status"] != "open" or not d["track"]:
            return []
        phases = self.flow.phases(d["track"])
        if d["phase"] not in phases:
            return []
        passed = phases[:phases.index(d["phase"])]
        out = []
        for ph in passed:
            gate = self.flow.gate_for(ph)
            if gate and gate not in out and self.latest_document(demand_id, self.flow.gate_documents[gate]) \
                    and not self._gate_open(demand_id, gate):
                out.append(gate)
        return out

    def decide(self, demand_id, gate, verdict, actor, message_id=None, condition=None, reason=None) -> str:
        d = self._demand(demand_id)
        if self.flow.gate_for(d["phase"]) != gate and gate not in self.late_gates(demand_id):
            raise Refused("wrong_phase", f"demand is in phase {d['phase']}, not at the {gate} gate")
        self._choice("verdict", verdict, VERDICTS)
        doc = self.latest_document(demand_id, self.flow.gate_documents[gate])
        if doc is None:
            raise Refused("document_missing", f"no {gate} document to decide on")
        by_proxy = 0
        if actor == "operator":
            msg = self._one("SELECT * FROM messages WHERE id=?", (message_id,)) if message_id else None
            if (msg is None or msg["kind"] != "operator" or msg["author"] != "operator"
                    or msg["created_at"] <= doc["created_at"]
                    or msg["demand_id"] not in (None, demand_id)):
                raise Refused("not_operator", "the decision must cite an operator message sent after the latest version")
            if self._one("SELECT 1 FROM decisions WHERE message_id=?", (message_id,)):
                raise Refused("message_used", "that operator message already backs another decision")
            if verdict in APPROVED and not _APPROVAL_WORDS.search(msg["text"] or ""):
                raise Refused("not_an_approval",
                              "the operator's message does not say they approve; ask them explicitly")
            if self.proxy_mode:
                by_proxy = 1  # the "operator" at the keyboard is the assistant acting by proxy: say so in the data
        elif actor == "assistant-proxy" and self.proxy_mode:
            by_proxy = 1
        else:
            raise Refused("not_operator", "only the operator decides gates")
        if verdict == "approved_with_condition" and not condition:
            raise Refused("condition_missing", "approved_with_condition needs the condition text")
        dec = new_id("dec")
        self._commit("decision", [self._ins("decisions", {
            "id": dec, "demand_id": demand_id, "gate": gate, "verdict": verdict,
            "condition": mask(condition) if condition else None, "actor": actor, "by_proxy": by_proxy,
            "message_id": message_id, "doc_version": doc["version"], "reason": mask(reason) if reason else None,
            "created_at": now()})])
        return dec

    def _gate_open(self, demand_id, gate) -> bool:
        """Open only if the latest decision approved the *latest* version of the gate's document."""
        row = self._one("SELECT verdict, doc_version FROM decisions WHERE demand_id=? AND gate=? "
                        "ORDER BY created_at DESC LIMIT 1", (demand_id, gate))
        doc = self.latest_document(demand_id, self.flow.gate_documents[gate])
        return bool(row and doc and row["verdict"] in APPROVED and row["doc_version"] == doc["version"])

    def _snapshot_row(self, demand_id: str, ts: float) -> dict:
        """Persistent record of a cycle at ready_for_merge: PRD/summary, TRD, report and decisions."""
        prd = self.latest_document(demand_id, "prd") or self.latest_document(demand_id, "summary")
        trd = self.latest_document(demand_id, "trd")
        data = report.compute(self.store, demand_id)
        data["demand"]["status"] = "ready_for_merge"
        decisions = [dict(r) for r in self.store.conn.execute(
            "SELECT id, gate, verdict, condition, actor, by_proxy, message_id, doc_version, reason, created_at "
            "FROM decisions WHERE demand_id=? ORDER BY created_at, id", (demand_id,)).fetchall()]
        return {
            "id": new_id("cyc"),
            "demand_id": demand_id,
            "created_at": str(ts),
            "prd_md": prd["content"] if prd else None,
            "trd_md": trd["content"] if trd else None,
            "report_html": report.render_html(data),
            "decisions_json": json.dumps(decisions, ensure_ascii=False, default=str),
        }

    def advance_phase(self, demand_id, actor) -> str:
        if actor not in PHASE_ADVANCERS:
            raise Refused("wrong_role", f"phases are advanced by {sorted(PHASE_ADVANCERS)}, not {actor!r}")
        d = self._demand(demand_id)
        if d["status"] != "open":
            raise Refused("closed", f"demand is {d['status']}")
        if not d["track"]:
            raise Refused("track_missing", "set the track before leaving the interview")
        gate = self.flow.gate_for(d["phase"])
        if gate and not self._gate_open(demand_id, gate):
            raise Refused("gate_pending", f"the {gate} gate needs the operator's approval of the latest version")
        # BUG-C fix: when leaving interview, the entry document for the next phase must already exist
        # (parity #39: PRD/TRD/summary always exist; track only controls depth, not existence)
        nxt = self.flow.next_phase(d["track"], d["phase"])
        if nxt is None:
            raise Refused("wrong_order", "already at the last phase")
        if d["phase"] == "interview":
            required_doc = self.flow.gate_for(nxt)
            if required_doc:
                if not self.latest_document(demand_id, required_doc):
                    raise Refused("document_missing",
                                  f"save the {required_doc} document before advancing to {nxt}")
        if d["phase"] == "execution":
            tasks = self.store.conn.execute("SELECT column_name FROM cards WHERE demand_id=? AND level='task'",
                                            (demand_id,)).fetchall()
            if not tasks or any(t[0] != "done" for t in tasks):
                raise Refused("tasks_open", "every task must be done before leaving execution")
            if d["track"] != "lean" and self.latest_document(demand_id, "trd") and \
                    not self._gate_open(demand_id, "trd"):
                raise Refused("trd_stale", "the latest TRD version is not approved by the operator; "
                                           "approve it before closing the cycle")
        nxt = self.flow.next_phase(d["track"], d["phase"])
        if nxt is None:
            raise Refused("wrong_order", "already at the last phase")
        t = now()
        upd: dict = {"phase": nxt}
        if nxt == "ready_for_merge":
            upd.update(status="ready_for_merge", closed_at=t)
        ops = [
            {"op": "update", "table": "demands", "set": upd, "where": {"id": demand_id}},
            self._ins("transitions", {"demand_id": demand_id, "from_state": d["phase"], "to_state": nxt,
                                      "actor": actor, "created_at": t}),
        ]
        if nxt == "ready_for_merge":
            ops.append(self._ins("cycle_snapshots", self._snapshot_row(demand_id, t)))
        self._commit("phase", ops)
        return nxt

    def restart_phase(self, demand_id, actor) -> str:
        """Roll back to the previous phase.  Manager-agent only; open demands only."""
        if actor != "manager-agent":
            raise Refused("manager_only", "only manager-agent may restart a phase")
        d = self._demand(demand_id)
        if d["status"] != "open":
            raise Refused("demand_closed", f"demand is {d['status']}; only open demands may have phases restarted")
        # find the transition that most recently brought us INTO the current phase via a forward advance
        # (exclude restart_phase transitions so double-restart walks back two distinct phases)
        row = self._one(
            "SELECT from_state FROM transitions WHERE demand_id=? AND card_id IS NULL "
            "AND to_state=? AND from_state IS NOT NULL AND (reason IS NULL OR reason!='restart_phase') "
            "ORDER BY id DESC LIMIT 1",
            (demand_id, d["phase"]),
        )
        if row is None:
            raise Refused("no_history", "no previous phase recorded for this demand")
        prev = row["from_state"]
        t = now()
        self._commit("restart_phase", [
            {"op": "update", "table": "demands", "set": {"phase": prev}, "where": {"id": demand_id}},
            self._ins("transitions", {"demand_id": demand_id, "from_state": d["phase"], "to_state": prev,
                                      "actor": actor, "reason": "restart_phase", "created_at": t}),
        ])
        return prev

    # ---- cards, criteria, evidence --------------------------------------------------------
    def create_card(self, demand_id, level, title, parent_id=None, assignee=None, complexity=None, impact=None,
                    risk=None, risk_dimension=None, justification=None, priority=0, is_evaluation: bool = False) -> str:
        self._demand(demand_id)
        self._choice("level", level, LEVELS)
        if justification is not None and not isinstance(justification, str):
            raise Refused("invalid", "justification must be a string")
        for name, v in (("complexity", complexity), ("impact", impact), ("risk", risk)):
            self._choice(name, v, SCORES)
        if not isinstance(is_evaluation, bool):
            raise Refused("invalid", "is_evaluation must be a boolean")
        if is_evaluation and (level != "task" or assignee != "scout-agent"):
            raise Refused("invalid", "evaluation cards must be tasks assigned to scout-agent")
        if level == "task" and assignee == "scout-agent" and not is_evaluation:
            raise Refused("evaluation_required", "tasks assigned to scout-agent must set is_evaluation=true")
        if impact == "high" and not (justification or "").strip():
            raise Refused("justification_required",
                          "impact=high requires a non-empty justification listing affected files")
        if level == "subtask" and any(v is not None for v in (complexity, impact, risk)):
            raise Refused("subtask_no_score", "subtasks have no complexity/impact/risk of their own")
        if level == "task":
            missing = [name for name, v in (("complexity", complexity), ("impact", impact), ("risk", risk))
                       if v is None]
            if missing:
                raise Refused("scores_required", f"a task requires complexity, impact and risk; missing {missing}")
            if not (justification or "").strip():
                raise Refused("justification_required",
                              "a task requires a non-empty justification listing affected files")
        if assignee is not None and assignee not in self.flow.agents:
            raise Refused("invalid", f"unknown assignee {assignee!r}")
        if parent_id is not None:
            parent = self._card(parent_id)
            if parent["demand_id"] != demand_id:
                raise Refused("invalid", "parent card belongs to another demand")
        cid = new_id(level[:3])
        self._commit("card", [self._ins("cards", {
            "id": cid, "demand_id": demand_id, "parent_id": parent_id, "level": level, "title": mask(title),
            "column_name": "planned", "assignee": assignee, "complexity": complexity, "impact": impact, "risk": risk,
            "risk_dimension": risk_dimension, "justification": mask(justification) if justification else None,
            "is_evaluation": int(is_evaluation), "priority": int(priority or 0), "created_at": now()})])
        return cid

    def _entered_at(self, card_id, column) -> float:
        row = self._one("SELECT max(created_at) FROM transitions WHERE card_id=? AND to_state=?", (card_id, column))
        return row[0] or 0.0

    def _fresh_evidence(self, card_id, since: float) -> dict:
        """Only evidence recorded after the card entered its current column counts (no stale scans or commits)."""
        rows = self.store.conn.execute(
            "SELECT kind, count(*) FROM evidence WHERE card_id=? AND created_at>=? GROUP BY kind", (card_id, since))
        return {r[0]: r[1] for r in rows}

    def move_card(self, card_id, to_column, actor, reason=None) -> None:
        card = self._card(card_id)
        if card["level"] == "epic":
            raise Refused("epic_not_movable", "epics close through their tasks")
        d = self._demand(card["demand_id"])
        frm = card["column_name"]
        if card["is_evaluation"]:
            if d["status"] != "open":
                raise Refused("closed", f"demand is {d['status']}")
            if (frm, to_column) != ("planned", "done"):
                raise Refused("illegal_move", "evaluation cards move only planned -> done (by scout-agent)")
            if actor != "scout-agent":
                raise Refused("wrong_role", f"{actor} cannot complete an evaluation card; only scout-agent may")
            ops = [{"op": "update", "table": "cards", "set": {"column_name": to_column}, "where": {"id": card_id}},
                   self._ins("transitions", {"demand_id": card["demand_id"], "card_id": card_id, "from_state": frm,
                                             "to_state": to_column, "actor": actor,
                                             "reason": mask(reason) if reason else None, "created_at": now()})]
            self._commit("transition", ops)
            return
        if d["phase"] == "plan_review":
            gate = self.flow.gate_for("plan_review")
            if gate and not self._gate_open(card["demand_id"], gate):
                raise Refused("gate_pending",
                               "the plan_review gate needs the operator's approval before cards can move to dev")
        if d["phase"] != "execution":
            raise Refused("wrong_phase", "cards move only during execution")
        cols = self.flow.card_columns
        if to_column not in cols:
            raise Refused("illegal_move", f"unknown column {to_column}")
        if frm == "done":
            raise Refused("illegal_move", f"done -> {to_column} is not allowed (a done card cannot be moved)")
        backward = (frm, to_column) in self.flow.card_backward
        forward = cols.index(to_column) == cols.index(frm) + 1
        if not (forward or backward):
            raise Refused("illegal_move", f"{frm} -> {to_column} is not allowed")
        allowed = MOVE_ROLES.get((frm, to_column), set())
        if actor not in allowed:
            raise Refused("wrong_role", f"{actor} cannot move a card {frm} -> {to_column} (allowed: {sorted(allowed)})")
        if forward:
            if to_column == "dev":
                demand_wip = d["wip_limit"] if "wip_limit" in d.keys() else 3
                effective_wip = min(demand_wip, self.global_wip_limit)
                dev_count = self._one(
                    "SELECT count(*) FROM cards WHERE demand_id=? AND column_name='dev' AND level!='epic'",
                    (card["demand_id"],))[0]
                if dev_count >= effective_wip:
                    raise Refused("wip_limit_reached",
                                  f"WIP limit reached ({dev_count}/{effective_wip} cards already in dev)")
            ev = self._fresh_evidence(card_id, self._entered_at(card_id, frm))
            if frm == "dev" and not ev.get("commit"):
                raise Refused("missing_evidence", "a commit must be recorded in this pass before security")
            if frm == "security":
                if not ev.get("security_scan"):
                    raise Refused("missing_evidence", "a security scan of this delivery is required before QA")
                if ev.get("finding_blocking", 0) > ev.get("finding_resolved", 0):
                    raise Refused("missing_evidence", "a blocking security finding is still open")
                # Severity policy (AC-12): open critical/high structured findings block security -> qa.
                # FINDING-L27: findings on the card, on its parent epic or on the whole demand all count.
                open_high = self._one(
                    "SELECT count(*) FROM security_findings WHERE demand_id=? "
                    "AND (card_id=? OR card_id IS NULL OR card_id=?) "
                    "AND status='open' AND severity IN ('critical','high')",
                    (card["demand_id"], card_id, card["parent_id"] or card_id))[0]
                if open_high:
                    raise Refused("security_finding_open",
                                  f"{open_high} open high/critical security finding(s) block this card")
            if frm == "qa":
                crit = self.store.conn.execute("SELECT status FROM criteria WHERE card_id=?", (card_id,)).fetchall()
                if not crit or any(c[0] != "verified" for c in crit):
                    raise Refused("criteria_open", "every acceptance criterion must be verified")
            if frm == "validation":
                need = ["product_validation"] if d["track"] == "lean" else ["architect_validation", "product_validation"]
                missing = [k for k in need if not ev.get(k)]
                if missing:
                    raise Refused("missing_evidence", f"missing {missing}")
                open_subs = self._one("SELECT count(*) FROM cards WHERE parent_id=? AND level='subtask' "
                                      "AND column_name!='done'", (card_id,))[0]
                if open_subs:
                    raise Refused("subtasks_open", f"{open_subs} subtask(s) are not done")
        ops = [{"op": "update", "table": "cards", "set": {"column_name": to_column}, "where": {"id": card_id}},
               self._ins("transitions", {"demand_id": card["demand_id"], "card_id": card_id, "from_state": frm,
                                         "to_state": to_column, "actor": actor,
                                         "reason": mask(reason) if reason else None, "created_at": now()})]
        if to_column == "done":
            ops.extend(self._epic_close_ops(card, card_id))
        self._commit("transition", ops)
        if backward:
            for (crit_id,) in self.store.conn.execute("SELECT id FROM criteria WHERE card_id=? AND status='verified'",
                                                      (card_id,)).fetchall():
                self._commit("criterion", [{"op": "update", "table": "criteria",
                                            "set": {"status": "open", "evidence_id": None, "updated_at": now()},
                                            "where": {"id": crit_id}}])

    def block_card(self, card_id: str, actor: str, reason: str | None = None) -> None:
        """Flag a card as blocked (operator or manager only)."""
        card = self._card(card_id)
        if card["level"] == "epic":
            raise Refused("epic_not_blockable", "epics cannot be blocked directly")
        if actor not in {"operator", "manager-agent"}:
            raise Refused("wrong_role", f"{actor} cannot block cards; use operator or manager-agent")
        ops = [{"op": "update", "table": "cards", "set": {"blocked": 1}, "where": {"id": card_id}},
               self._ins("transitions", {"demand_id": card["demand_id"], "card_id": card_id,
                                         "from_state": card["column_name"], "to_state": "blocked",
                                         "actor": actor, "reason": mask(reason) if reason else None,
                                         "created_at": now()})]
        self._commit("transition", ops)

    def prioritize_card(self, card_id: str, priority: int, actor: str) -> None:
        """Set the priority of a card (operator or manager only)."""
        card = self._card(card_id)
        if actor not in {"operator", "manager-agent"}:
            raise Refused("wrong_role", f"{actor} cannot prioritize cards; use operator or manager-agent")
        if not isinstance(priority, int):
            raise Refused("invalid", "priority must be an integer")
        ops = [{"op": "update", "table": "cards", "set": {"priority": priority}, "where": {"id": card_id}}]
        self._commit("card", ops)

    @staticmethod
    def _require_touch_role(actor: str) -> None:
        if actor not in {"operator", "manager-agent"}:
            raise Refused("wrong_role", f"{actor} cannot touch stuck cards; use operator or manager-agent")

    def _card_touch_count(self, card_id: str) -> int:
        row = self._one(
            "SELECT count(*) FROM card_audits WHERE card_id=? AND action IN ('unlock','retry')", (card_id,))
        return row[0] if row else 0

    def unlock_card(self, card_id: str, actor: str, reason: str | None = None) -> str:
        """Audited unlock of a blocked card (#79). Operator/manager only; touches are limited."""
        card = self._card(card_id)
        self._require_touch_role(actor)
        if card["level"] == "epic":
            raise Refused("epic_not_touchable", "epics are not unlocked directly")
        if not card["blocked"]:
            raise Refused("not_blocked", f"card {card_id} is not blocked")
        if self._card_touch_count(card_id) >= CARD_TOUCH_LIMIT:
            raise Refused("touch_limit_reached",
                          f"card {card_id} reached the limit of {CARD_TOUCH_LIMIT} audited touches")
        audit_id = new_id("aud")
        t = now()
        masked = mask(reason) if reason else None
        ops = [
            {"op": "update", "table": "cards", "set": {"blocked": 0}, "where": {"id": card_id}},
            self._ins("transitions", {"demand_id": card["demand_id"], "card_id": card_id,
                                      "from_state": "blocked", "to_state": card["column_name"],
                                      "actor": actor, "reason": masked, "created_at": t}),
            self._ins("card_audits", {"id": audit_id, "demand_id": card["demand_id"], "card_id": card_id,
                                      "action": "unlock", "actor": actor, "reason": masked,
                                      "detail": json.dumps({"column": card["column_name"]}), "created_at": t}),
        ]
        self._commit("card_unlock", ops)
        return audit_id

    def retry_card(self, card_id: str, actor: str, reason: str | None = None) -> dict:
        """Audited retry of a stuck card (#79): clears blocked, returns post-dev cards to dev
        (reopening verified criteria), resets stuck dispatcher items. Operator/manager only."""
        card = self._card(card_id)
        self._require_touch_role(actor)
        if card["level"] == "epic":
            raise Refused("epic_not_touchable", "epics are not retried directly")
        frm = card["column_name"]
        if frm == "done":
            raise Refused("already_done", f"card {card_id} is already done")
        if self._card_touch_count(card_id) >= CARD_TOUCH_LIMIT:
            raise Refused("touch_limit_reached",
                          f"card {card_id} reached the limit of {CARD_TOUCH_LIMIT} audited touches")
        dem = self._demand(card["demand_id"])
        to = "dev" if frm in ("security", "qa", "validation") else frm
        if to != frm and dem["phase"] != "execution":
            raise Refused("wrong_phase", "cards move only during execution")
        audit_id = new_id("aud")
        t = now()
        masked = mask(reason) if reason else None
        card_set: dict = {"blocked": 0}
        ops = []
        if to != frm:
            card_set["column_name"] = to
            ops.append(self._ins("transitions", {
                "demand_id": card["demand_id"], "card_id": card_id, "from_state": frm,
                "to_state": to, "actor": actor, "reason": masked, "created_at": t}))
            for (crit_id,) in self.store.conn.execute(
                    "SELECT id FROM criteria WHERE card_id=? AND status='verified'", (card_id,)).fetchall():
                ops.append({"op": "update", "table": "criteria",
                            "set": {"status": "open", "evidence_id": None, "updated_at": now()},
                            "where": {"id": crit_id}})
        ops.insert(0, {"op": "update", "table": "cards", "set": card_set, "where": {"id": card_id}})
        for status in ("gave_up", "claimed", "waiting"):
            ops.append({"op": "update", "table": "dispatcher_items",
                        "set": {"status": "queued", "attempts": 0, "claimed_by": None, "claimed_at": None,
                                "claim_expires_at": None, "available_at": t, "last_error": None,
                                "updated_at": t},
                        "where": {"card_id": card_id, "status": status}})
        ops.append(self._ins("card_audits", {
            "id": audit_id, "demand_id": card["demand_id"], "card_id": card_id, "action": "retry",
            "actor": actor, "reason": masked,
            "detail": json.dumps({"from_column": frm, "to_column": to}), "created_at": t}))
        self._commit("card_retry", ops)
        return {"audit_id": audit_id, "from_column": frm, "to_column": to}

    def verify_card(self, card_id: str, actor: str) -> dict:
        """Audited artifact verification for a stuck card (#79), read-only on the card."""
        card = self._card(card_id)
        self._require_touch_role(actor)
        demand = self._demand(card["demand_id"])
        items = [dict(r) for r in self.store.conn.execute(
            "SELECT id, status, attempts, max_attempts, available_at, last_error, claim_expires_at "
            "FROM dispatcher_items WHERE card_id=? ORDER BY created_at", (card_id,)).fetchall()]
        criteria = [dict(r) for r in self.store.conn.execute(
            "SELECT id, status FROM criteria WHERE card_id=? ORDER BY id", (card_id,)).fetchall()]
        ev = self._fresh_evidence(card_id, self._entered_at(card_id, card["column_name"]))
        problems = []
        if card["blocked"]:
            problems.append("card is blocked")
        if any(i["status"] == "gave_up" for i in items):
            problems.append("dispatcher item gave_up")
        if (card["column_name"] in ("qa", "validation", "done") and criteria
                and any(c["status"] != "verified" for c in criteria)):
            problems.append("criteria not verified")
        summary = {"card_id": card_id, "column": card["column_name"], "blocked": bool(card["blocked"]),
                   "demand_phase": demand["phase"], "criteria": criteria, "evidence": ev,
                   "dispatcher_items": items, "problems": problems, "healthy": not problems}
        audit_id = new_id("aud")
        self._commit("card_verify", [self._ins("card_audits", {
            "id": audit_id, "demand_id": card["demand_id"], "card_id": card_id, "action": "verify",
            "actor": actor, "reason": None, "detail": mask(json.dumps(summary)), "created_at": now()})])
        summary["audit_id"] = audit_id
        return summary

    def add_card_dep(self, card_id: str, depends_on: str) -> None:
        """Register that card_id depends on depends_on completing first (planned -> dev blocked until dep is done)."""
        card = self._card(card_id)
        dep = self._card(depends_on)
        if card["demand_id"] != dep["demand_id"]:
            raise Refused("invalid", "card and dependency must belong to the same demand")
        if card_id == depends_on:
            raise Refused("invalid", "a card cannot depend on itself")
        # Check for cycles: depends_on must not (transitively) depend on card_id.
        visited: set = set()
        queue = [depends_on]
        while queue:
            node = queue.pop()
            if node == card_id:
                raise Refused("cycle", "adding this dependency would create a cycle")
            if node in visited:
                continue
            visited.add(node)
            rows = self.store.conn.execute(
                "SELECT depends_on FROM card_deps WHERE card_id=?", (node,)).fetchall()
            queue.extend(r[0] for r in rows)
        self._commit("card_dep", [self._ins("card_deps", {"card_id": card_id, "depends_on": depends_on})])

    def _epic_close_ops(self, card, card_id) -> list:
        """Extra ops (same journal entry) that close the parent epic once all its direct task children are done."""
        if not card["parent_id"]:
            return []
        epic = self._one("SELECT * FROM cards WHERE id=?", (card["parent_id"],))
        if epic is None or epic["level"] != "epic" or epic["column_name"] == "done":
            return []
        children = self.store.conn.execute(
            "SELECT id, column_name FROM cards WHERE parent_id=? AND level='task'", (epic["id"],)).fetchall()
        if not children:
            return []
        # The card moving to done counts as done even though the row is updated in this same commit.
        if any(ch["id"] != card_id and ch["column_name"] != "done" for ch in children):
            return []
        return [
            {"op": "update", "table": "cards", "set": {"column_name": "done"}, "where": {"id": epic["id"]}},
            self._ins("transitions", {"demand_id": card["demand_id"], "card_id": epic["id"],
                                      "from_state": epic["column_name"], "to_state": "done",
                                      "actor": "manager-agent", "reason": None, "created_at": now()}),
        ]

    def add_criterion(self, demand_id, source, text, card_id=None, actor=None) -> str:
        if actor not in CRITERION_AUTHORS:
            raise Refused("wrong_role", f"acceptance criteria are added by {sorted(CRITERION_AUTHORS)}, not {actor!r}")
        self._demand(demand_id)
        self._choice("source", source, CRITERION_SOURCES)
        if card_id is not None:
            card = self._card(card_id)
            if card["demand_id"] != demand_id:
                raise Refused("invalid", "card belongs to another demand")
            if actor == "qa-agent" and card["column_name"] == "done":
                raise Refused("wrong_column", "QA may only close existing criteria on a done card")
        cid = new_id("crt")
        self._commit("criterion", [self._ins("criteria", {"id": cid, "demand_id": demand_id, "card_id": card_id,
                                                           "source": source, "text": mask(text), "status": "open",
                                                           "updated_at": now()})])
        return cid

    def set_criterion(self, criterion_id, status, evidence_id, actor) -> None:
        self._choice("status", status, CRITERION_STATUS)
        crit = self._one("SELECT * FROM criteria WHERE id=?", (criterion_id,))
        if crit is None:
            raise Refused("invalid", f"no criterion {criterion_id}")
        if actor != "qa-agent":
            raise Refused("wrong_role", "only the qa-agent sets acceptance criteria")
        if crit["card_id"] and self._card(crit["card_id"])["column_name"] == "done":
            if crit["status"] != "open" or status == "open":
                raise Refused("wrong_column", "QA may only close existing open criteria on a done card")
        if status == "verified":
            if not evidence_id:
                raise Refused("missing_evidence", "a verified criterion needs evidence")
            ev = self._one("SELECT card_id, demand_id, kind FROM evidence WHERE id=?", (evidence_id,))
            if ev is None or ev["demand_id"] != crit["demand_id"] or (crit["card_id"] and ev["card_id"] != crit["card_id"]):
                raise Refused("missing_evidence", "the evidence does not exist or belongs to another card")
            allowed_kinds = ("test_result",) if crit["source"] == "trd" else ("test_result", "product_validation")
            if ev["kind"] not in allowed_kinds:
                raise Refused("evidence_kind_required",
                              f"criteria from {crit['source']} are verified with {' or '.join(allowed_kinds)} evidence")
        self._commit("criterion", [{"op": "update", "table": "criteria",
                                    "set": {"status": status, "evidence_id": evidence_id, "updated_at": now()},
                                    "where": {"id": criterion_id}}])

    def add_evidence(self, demand_id, kind, data, card_id=None, commit_sha=None, author=None) -> str:
        self._demand(demand_id)
        roles = EVIDENCE_ROLES.get(kind)
        if roles is not None and author not in roles:
            raise Refused("wrong_role", f"{kind} evidence is recorded by {sorted(roles)}, not {author!r}")
        if card_id is not None and self._card(card_id)["demand_id"] != demand_id:
            raise Refused("invalid", "card belongs to another demand")
        if kind == "architect_validation":
            self._check_trd_line(demand_id, data)
        if kind == report.LEARNING_KIND:
            try:
                text = data if isinstance(data, str) else bytes(data).decode("utf-8")
                report.parse_learning(text)
            except (ValueError, UnicodeDecodeError) as exc:
                raise Refused("invalid", f"{report.LEARNING_KIND} content invalid: {exc}") from exc
        if isinstance(data, str):
            raw = mask(data).encode("utf-8")
        else:
            raw = bytes(data)
            try:
                raw = mask(raw.decode("utf-8")).encode("utf-8")
            except UnicodeDecodeError:
                pass  # binary evidence is stored as-is (not masked)
        limit = int(os.environ.get("NUSM_EVIDENCE_MAX", DEFAULT_EVIDENCE_MAX))
        packed = zlib.compress(raw, 9)
        truncated = 0
        if len(packed) > limit:
            h = min(65536, max(1, limit // 2))
            packed = zlib.compress(raw[:h] + TRUNC_MARK + raw[-h:], 9)
            truncated = 1
        eid = new_id("evd")
        self._commit("evidence", [self._ins("evidence", {
            "id": eid, "demand_id": demand_id, "card_id": card_id, "kind": kind, "data": packed, "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(), "truncated": truncated, "commit_sha": commit_sha,
            "author": author, "created_at": now()})])
        return eid

    _TRD_LINE = re.compile(r"(?im)^\s*trd\s*:\s*(unchanged|v(\d+))\b")

    def _check_trd_line(self, demand_id, data) -> None:
        """TRD-update step: every architect validation states whether the card changed the TRD.

        `trd: unchanged` when schema, interfaces and decisions are as the TRD says; otherwise the architect saves
        a new TRD version first and cites it (`trd: vN`, N = the latest version). Leaving execution then needs the
        operator's approval of that latest version, so the TRD cannot silently fall behind the code.
        """
        text = data if isinstance(data, str) else bytes(data).decode("utf-8", "replace")
        m = self._TRD_LINE.search(text)
        if not m:
            raise Refused("trd_line_missing", "architect_validation must state `trd: unchanged` or `trd: vN` "
                                              "(N = the TRD version saved for this card's changes)")
        if m.group(2):
            latest = self.latest_document(demand_id, "trd")
            if not latest or latest["version"] != int(m.group(2)):
                have = latest["version"] if latest else "none"
                raise Refused("trd_version_mismatch", f"cited TRD v{m.group(2)} but the latest saved TRD is v{have}")

    def read_evidence(self, evidence_id) -> bytes:
        row = self._one("SELECT data FROM evidence WHERE id=?", (evidence_id,))
        if row is None:
            raise Refused("invalid", f"no evidence {evidence_id}")
        return zlib.decompress(row[0])

    # ---- claims, runs, checkpoints -------------------------------------------------------
    def add_claim(self, demand_id, agent, claim, kind, ref) -> str:
        self._demand(demand_id)
        self._choice("kind", kind, CLAIM_KINDS)
        cid = new_id("clm")
        self._commit("claim", [self._ins("claims", {"id": cid, "demand_id": demand_id, "agent": agent,
                                                     "claim": mask(claim), "kind": kind, "ref": ref})])
        return cid

    def record_run(self, agent, status="ok", **usage) -> int:
        row = {"agent": agent, "status": status, "created_at": now()}
        for k in ("demand_id", "card_id", "session_id", "provider", "model", "input_tokens", "output_tokens",
                  "cache_read", "cache_write", "duration_ms"):
            if k in usage:
                row[k] = usage[k]
        return self._commit("run", [self._ins("runs", row)])["rowids"][0]

    def record_checkpoint(self, event, session_id=None, tool=None, detail=None) -> None:
        detail = mask_detail(detail or {})
        self._commit("checkpoint", [self._ins("checkpoints", {
            "session_id": session_id, "event": event, "tool": tool,
            "detail": json.dumps(detail, ensure_ascii=False), "created_at": now()})])

    def bind_host(self, session_id, demand_id) -> None:
        """The operator's own session starts working on a demand: its messages now belong to that demand."""
        self._demand(demand_id)
        row = self._one("SELECT agent, demand_id FROM sessions WHERE session_id=?", (session_id,))
        if row is None:
            self._commit("session", [self._ins("sessions", {"session_id": session_id, "agent": "host",
                                                             "demand_id": demand_id, "created_at": now()})])
        elif row["agent"] == "host" and row["demand_id"] != demand_id:
            self._commit("session", [{"op": "update", "table": "sessions", "set": {"demand_id": demand_id},
                                      "where": {"session_id": session_id}}])

    def bind_session(self, session_id, agent, demand_id, card_id=None) -> None:
        if agent not in self.flow.agents:
            raise Refused("unknown_agent", agent)
        if self._one("SELECT 1 FROM sessions WHERE session_id=?", (session_id,)):
            return
        self._commit("session", [self._ins("sessions", {"session_id": session_id, "agent": agent,
                                                         "demand_id": demand_id, "card_id": card_id,
                                                         "created_at": now()})])

    # ---- turn guard ----------------------------------------------------------------------------
    def check_turn(self, demand_id, agent, card_id=None, consult=False) -> None:
        """Refuse an agent turn that the flow does not allow right now (checked before any session starts)."""
        d = self._demand(demand_id)
        if agent not in self.flow.agents:
            raise Refused("unknown_agent", agent)
        if consult:
            return  # a consultation answers a question; commits are still blocked outside execution by the hook
        if agent == "manager-agent":
            return  # the manager closes cycles (ready_for_merge/cancelled) and reports at any time
        if d["status"] != "open":
            raise Refused("closed", f"demand is {d['status']}")
        if agent == "planner-agent" and d["phase"] not in ("planning", "plan_review"):
            raise Refused("wrong_phase", f"the planner works in planning; the demand is in {d['phase']}")
        if agent == "security-agent" and d["phase"] == "interview" and card_id is None:
            return  # v0.1: read-only risk look before the track is fixed
        if agent in CARD_AGENT_COLUMNS:
            if d["phase"] not in WORK_PHASES:
                raise Refused("wrong_phase", f"{agent} works only on task cards during execution; the demand is in "
                                             f"phase {d['phase']} (a gate may still need the operator's approval)")
            if not card_id:
                raise Refused("card_missing", f"{agent} needs --card <card_id>")
            card = self._card(card_id)
            if card["demand_id"] != demand_id:
                raise Refused("invalid", "card belongs to another demand")
            if card["column_name"] not in CARD_AGENT_COLUMNS[agent]:
                # Criterion-closing turn: qa-agent may work on a done card only while it has an open criterion,
                # to record test_result evidence and close it with set_criterion. It still cannot move the card
                # (move_card refuses every move from done) or change anything else.
                if agent == "qa-agent" and card["column_name"] == "done":
                    open_crit = self._one(
                        "SELECT 1 FROM criteria WHERE card_id=? AND status='open' LIMIT 1", (card_id,))
                    if open_crit is not None:
                        return
                raise Refused("wrong_column", f"card {card_id} is in {card['column_name']}; {agent} works on "
                                              f"cards in {list(CARD_AGENT_COLUMNS[agent])}")

    def gate_status(self, demand_id) -> dict:
        """What the database says about each gate (agents must not claim more than this)."""
        out = {}
        for gate, kind in self.flow.gate_documents.items():
            doc = self.latest_document(demand_id, kind)
            dec = self._one("SELECT verdict, doc_version FROM decisions WHERE demand_id=? AND gate=? "
                            "ORDER BY created_at DESC LIMIT 1", (demand_id, gate))
            if doc is None and dec is None:
                continue
            approved = bool(dec and doc and dec["verdict"] in APPROVED and dec["doc_version"] == doc["version"])
            out[gate] = {"document_version": doc["version"] if doc else None,
                         "decision": dict(dec) if dec else None, "approved": approved}
        return out

    # ---- deletion ---------------------------------------------------------------------------
    def delete(self, scope: dict, actor, order_message_id) -> int:
        if actor != "manager-agent":
            raise Refused("not_manager", "only the manager-agent deletes data")
        msg = self._one("SELECT author, kind FROM messages WHERE id=?", (order_message_id,)) if order_message_id else None
        if msg is None or msg["author"] != "operator" or msg["kind"] != "operator":
            raise Refused("no_operator_order", "deletion needs an operator order")
        demand_id = scope.get("demand_id")
        if not demand_id:
            raise Refused("bad_scope", "only {'demand_id': ...} scopes are supported")
        self._demand(demand_id)
        total = 1
        for t in DEMAND_TABLES:
            total += self._one(f"SELECT count(*) FROM {t} WHERE demand_id=?", (demand_id,))[0]
        ops = [{"op": "delete", "table": t, "where": {"demand_id": demand_id}} for t in DEMAND_TABLES]
        ops.append({"op": "delete", "table": "demands", "where": {"id": demand_id}})
        ops.append(self._ins("deletions", {"ordered_by_message": order_message_id, "executed_by": actor,
                                           "scope": json.dumps(scope), "count": total, "created_at": now()}))
        self._commit("deletion", ops)
        return total

    def delete_project(self, project_id, actor, order_message_id) -> int:
        """FINDING-L33: remove a project that has no demands, with the same operator-order rule and the
        same audit row (``deletions``) as demand deletion. Projects that still own data are refused."""
        if actor != "manager-agent":
            raise Refused("not_manager", "only the manager-agent deletes data")
        msg = self._one("SELECT author, kind FROM messages WHERE id=?", (order_message_id,)) if order_message_id else None
        if msg is None or msg["author"] != "operator" or msg["kind"] != "operator":
            raise Refused("no_operator_order", "deletion needs an operator order")
        if self._one("SELECT 1 FROM projects WHERE id=?", (project_id,)) is None:
            raise Refused("invalid", f"no project {project_id}")
        owned = sum(self._one(f"SELECT count(*) FROM {t} WHERE project_id=?", (project_id,))[0]
                    for t in ("demands", "atlas_rules", "atlas_tech"))
        if owned:
            raise Refused("project_not_empty", f"project {project_id} still owns {owned} row(s); delete its demands first")
        self._commit("project_delete", [
            {"op": "delete", "table": "projects", "where": {"id": project_id}},
            self._ins("deletions", {"ordered_by_message": order_message_id, "executed_by": actor,
                                    "scope": json.dumps({"project_id": project_id}), "count": 1,
                                    "created_at": now()})])
        return 1


def mask_detail(detail):
    """Mask strings inside a checkpoint detail *before* JSON serialisation (never mask JSON text)."""
    from .redact import mask_obj
    return mask_obj(detail)
