"""Cycle report: every number is computed from the database by code. Missing data renders as '—'."""
from __future__ import annotations

import json
import zlib
from collections import defaultdict
from html import escape

from .store import Store

DASH = "—"

LEARNING_KIND = "learning_opportunities"
# key in the stored JSON, pt-BR label (HTML), English label (markdown)
LEARNING_SECTIONS = (
    ("went_well", "O que foi bem", "What went well"),
    ("went_badly", "O que foi mal", "What went poorly"),
    ("recommendations", "O que mudar na próxima demanda", "What to change in the next demand"),
)


def parse_learning(text: str) -> dict:
    """Validate the learning_opportunities JSON: {went_well, went_badly, recommendations} of strings."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("content must be a JSON object")
    out: dict = {}
    for key, _, _ in LEARNING_SECTIONS:
        items = data.get(key)
        if not isinstance(items, list) or not all(isinstance(x, str) and x.strip() for x in items):
            raise ValueError(f"{key} must be a list of non-empty strings")
        out[key] = [x.strip() for x in items]
    return out


def _latest_learning(store: Store, demand_id: str):
    row = store.conn.execute(
        "SELECT data FROM evidence WHERE demand_id=? AND kind=? ORDER BY created_at DESC LIMIT 1",
        (demand_id, LEARNING_KIND)).fetchone()
    if row is None:
        return None
    try:
        return parse_learning(zlib.decompress(row[0]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, zlib.error):
        return None

PHASE_LABELS = {
    "interview": "Entrevista", "prd_review": "Aprovação do PRD", "assessment": "Avaliação",
    "trd_draft": "Rascunho do TRD", "trd_review": "Aprovação do TRD", "planning": "Planejamento",
    "plan_review": "Revisão do plano", "execution": "Execução", "validation": "Validação",
    "summary_review": "Aprovação do resumo", "ready_for_merge": "Pronta para merge",
}
STATUS_LABELS = {"open": "Aberta", "ready_for_merge": "Pronta para merge", "cancelled": "Cancelada"}
TRACK_LABELS = {"standard": "padrão", "reinforced": "reforçada", "lean": "enxuta"}
CLAIM_CATEGORIES = (
    ("verified", "verificadas"), ("contradicted", "contraditórias"), ("unverifiable", "não verificáveis"),
    ("no_evidence", "sem evidência"), ("unchecked", "não checadas"),
)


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
        "learning": _latest_learning(store, demand_id),
    }


def kit_history(store: Store, demand_id: str | None = None) -> list[dict]:
    """Self-audit history: demands marked is_kit_cycle=1, with their cycle snapshot when recorded."""
    sql = ("SELECT d.id AS demand_id, d.title, d.track, d.phase, d.status, "
           "s.id AS snapshot_id, s.created_at AS snapshot_at, "
           "s.prd_md IS NOT NULL AS has_prd, s.trd_md IS NOT NULL AS has_trd, "
           "s.report_html IS NOT NULL AS has_report, s.decisions_json "
           "FROM demands d LEFT JOIN cycle_snapshots s ON s.demand_id=d.id "
           "WHERE d.is_kit_cycle=1")
    args: list = []
    if demand_id is not None:
        sql += " AND d.id=?"
        args.append(demand_id)
    sql += " ORDER BY d.created_at, s.created_at"
    out = []
    for r in store.conn.execute(sql, args).fetchall():
        row = dict(r)
        raw = row.pop("decisions_json", None)
        try:
            decisions = json.loads(raw) if raw else []
        except ValueError:
            decisions = []
        row["has_prd"] = bool(row["has_prd"])
        row["has_trd"] = bool(row["has_trd"])
        row["has_report"] = bool(row["has_report"])
        row["decision_count"] = len(decisions) if isinstance(decisions, list) else 0
        out.append(row)
    return out


def render_kit_history(rows: list[dict]) -> str:
    """pt-BR Markdown table of the kit self-audit cycles (no snapshot -> '—')."""
    lines = ["# Histórico de ciclos do kit", ""]
    if not rows:
        lines.append("Nenhum ciclo do kit registrado.")
        return "\n".join(lines) + "\n"
    lines += ["| Demanda | Título | Trilha | Status | Snapshot | PRD | TRD | Relatório | Decisões |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        has_snap = r.get("snapshot_id") is not None
        lines.append(
            f"| {r['demand_id']} | {r['title'] or DASH} | {_fmt(r.get('track'))} | {_fmt(r.get('status'))} | "
            f"{_fmt(r.get('snapshot_id'))} | {'sim' if r.get('has_prd') else DASH} | "
            f"{'sim' if r.get('has_trd') else DASH} | {'sim' if r.get('has_report') else DASH} | "
            f"{r['decision_count'] if has_snap else DASH} |")
    return "\n".join(lines) + "\n"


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
    learning = data.get("learning") or {}
    out += ["", "## Learning opportunities", ""]
    for key, _, en in LEARNING_SECTIONS:
        out.append(f"### {en}")
        items = learning.get(key) or []
        out += [f"- {item}" for item in items] if items else [f"- {DASH}"]
        out.append("")
    out += ["## Methodology & limitations", "",
            "- Every number above is computed by code from the Now U See Me database; no model estimates numbers.",
            "- `—` means there is no data, not zero.",
            "- Verified claims only cover statements the agents registered; unregistered statements are not measured.",
            "- Production metrics (deploys, incidents) are out of the kit's reach: the flow ends at ready-for-merge."]
    return "\n".join(out) + "\n"


def _esc(value) -> str:
    return escape(str(value), quote=True)


def _label(mapping: dict, value) -> str:
    if value is None:
        return DASH
    return _esc(mapping.get(value, value))


def _fmt_html(value) -> str:
    return _esc(_fmt(value))


def render_html(data: dict) -> str:
    """Self-contained HTML5 page in pt-BR with the same sections as render_markdown."""
    d = data["demand"]
    title = _esc(d["title"] if d["title"] is not None else DASH)
    phases = data["phase_durations_s"] or {}
    if phases:
        phase_rows = "".join(
            f"<tr><td>{_label(PHASE_LABELS, k)}</td><td class=\"num\">{_fmt_html(v)}</td></tr>"
            for k, v in phases.items())
    else:
        phase_rows = f"<tr><td>{DASH}</td><td class=\"num\">{DASH}</td></tr>"

    claims = data["claims"] or {}
    if claims:
        claim_rows = "".join(
            f"<tr><td>{_esc(agent)}</td>" + "".join(
                f"<td class=\"num\">{_esc(v.get(key, 0))}</td>" for key, _ in CLAIM_CATEGORIES) + "</tr>"
            for agent, v in claims.items())
    else:
        claim_rows = "<tr>" + "".join(f"<td>{DASH}</td>" for _ in range(1 + len(CLAIM_CATEGORIES))) + "</tr>"

    tokens = data["tokens"] or {}
    if tokens:
        token_rows = "".join(
            f"<tr><td>{_esc(agent)}</td><td class=\"num\">{_fmt_html(t['calls'])}</td>"
            f"<td class=\"num\">{_fmt_html(t['input'])}</td><td class=\"num\">{_fmt_html(t['output'])}</td>"
            f"<td class=\"num\">{_fmt_html(t['cache_read'])}</td><td class=\"num\">{_fmt_html(t['cache_write'])}</td></tr>"
            for agent, t in tokens.items())
    else:
        token_rows = "<tr>" + "".join(f"<td>{DASH}</td>" for _ in range(6)) + "</tr>"

    claim_heads = "".join(f"<th class=\"num\">{label}</th>" for _, label in CLAIM_CATEGORIES)
    metrics = [
        ("Tempo de espera humana nos portões (s)", _fmt_html(data.get("human_wait_s"))),
        ("Ciclos dev ↔ QA", _fmt_html(data.get("dev_qa_loops"))),
        ("Retornos de segurança", _fmt_html(data.get("security_returns"))),
        ("Rendimento de primeira passagem em QA", _fmt_html(data.get("fpy"))),
        ("Falhas operacionais (queda/limite/tempo esgotado)", _fmt_html(data.get("operational_failures"))),
        ("Falhas de qualidade (retrabalho)", _fmt_html(data.get("quality_failures"))),
        ("Decisões em nome do operador", _fmt_html(data.get("by_proxy_decisions"))),
    ]
    metric_items = "".join(
        f"<li><span>{label}</span><strong class=\"num\">{value}</strong></li>" for label, value in metrics)

    learning = data.get("learning") or {}
    learning_html = ""
    for key, label, _ in LEARNING_SECTIONS:
        items = learning.get(key) or []
        entries = "".join(f"<li>{_esc(item)}</li>" for item in items) if items else f"<li>{DASH}</li>"
        learning_html += f"<h3>{_esc(label)}</h3><ul class=\"notes\">{entries}</ul>"

    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Relatório do ciclo — {title}</title>
<style>
  :root {{
    --bg: var(--background, #0f1115);
    --fg: var(--foreground, #e6e8ee);
    --muted: var(--muted-foreground, #8b93a7);
    --link: var(--accent, #7c9cff);
    --line: var(--border, #2a2f3a);
    --panel: var(--card, #171a21);
    --panel2: color-mix(in srgb, var(--fg) 6%, var(--panel));
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--fg);
    font: 14px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }}
  .page {{ max-width: 960px; margin: 0 auto; padding: 24px 20px 48px; display: grid; gap: 16px; }}
  .card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 16px 18px; }}
  h1 {{ margin: 0 0 10px; font-size: 21px; line-height: 1.3; overflow-wrap: anywhere; }}
  h2 {{ margin: 0 0 12px; font-size: 13px; text-transform: uppercase; letter-spacing: .8px; color: var(--muted); }}
  h3 {{ margin: 18px 0 8px; font-size: 13px; color: var(--muted); }}
  .meta {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px 18px; margin: 0; }}
  .meta div {{ min-width: 0; }}
  .meta dt {{ font-size: 11px; text-transform: uppercase; letter-spacing: .6px; color: var(--muted); }}
  .meta dd {{ margin: 2px 0 0; overflow-wrap: anywhere; }}
  .meta .status {{ color: var(--link); }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }}
  th {{ color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .5px; font-weight: 600; }}
  tbody tr:last-child td {{ border-bottom: 0; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .metrics {{ list-style: none; margin: 0; padding: 0; display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 8px 16px; }}
  .metrics li {{ display: flex; justify-content: space-between; gap: 12px;
    padding: 7px 10px; background: var(--panel2); border: 1px solid var(--line); border-radius: 8px; }}
  .metrics span {{ color: var(--muted); }}
  .notes {{ margin: 0; padding-left: 20px; color: var(--muted); display: grid; gap: 6px; }}
  @media (max-width: 640px) {{
    .page {{ padding: 14px 12px 32px; }}
    .card {{ padding: 13px 12px; }}
    h1 {{ font-size: 18px; }}
  }}
</style>
</head>
<body>
<main class="page">
  <header class="card">
    <h1>Relatório do ciclo — {title}</h1>
    <dl class="meta">
      <div><dt>Título</dt><dd>{title}</dd></div>
      <div><dt>ID</dt><dd>{_esc(d["id"])}</dd></div>
      <div><dt>Trilha</dt><dd>{_label(TRACK_LABELS, d["track"])}</dd></div>
      <div><dt>Status</dt><dd class="status">{_label(STATUS_LABELS, d["status"])}</dd></div>
    </dl>
  </header>
  <section class="card">
    <h2>Fluxo</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Fase</th><th class="num">Segundos</th></tr></thead>
        <tbody>{phase_rows}</tbody>
      </table>
    </div>
    <h3>Métricas</h3>
    <ul class="metrics">{metric_items}</ul>
  </section>
  <section class="card">
    <h2>Afirmações verificadas</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Agente</th>{claim_heads}</tr></thead>
        <tbody>{claim_rows}</tbody>
      </table>
    </div>
  </section>
  <section class="card">
    <h2>Tokens</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Agente</th><th class="num">chamadas</th><th class="num">entrada</th>
          <th class="num">saída</th><th class="num">leitura de cache</th><th class="num">escrita de cache</th></tr></thead>
        <tbody>{token_rows}</tbody>
      </table>
    </div>
  </section>
  <section class="card">
    <h2>Oportunidades de aprendizado</h2>
    {learning_html}
  </section>
  <section class="card">
    <h2>Metodologia e limitações</h2>
    <ul class="notes">
      <li>Todos os números acima são calculados por código a partir do banco do Now U See Me; nenhum modelo estima números.</li>
      <li><code>—</code> significa sem dados, não zero.</li>
      <li>As afirmações verificadas cobrem apenas declarações que os agentes registraram; declarações não registradas não são medidas.</li>
      <li>Métricas de produção (deploys, incidentes) estão fora do alcance do kit: o fluxo termina em pronta para merge.</li>
    </ul>
  </section>
</main>
</body>
</html>
"""
