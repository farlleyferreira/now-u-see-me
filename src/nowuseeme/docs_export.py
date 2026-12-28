"""Export human-readable documents into the project and re-import operator edits."""
from __future__ import annotations

import hashlib
import json
import re
from html import escape
from pathlib import Path

from . import report
from .redact import mask
from .store import Store

HUMAN_KINDS = ("prd", "trd", "threat", "atlas_rules", "atlas_tech", "summary")
_HEADER = re.compile(r"^<!-- nowuseeme: kind=(?P<kind>\S+) version=(?P<version>\d+) sha256=(?P<sha>[0-9a-f]{64}) -->\n")

_DOC_TITLES = {
    "prd": "PRD",
    "trd": "TRD",
    "summary": "Resumo",
    "threat": "Modelo de Ameaças",
    "atlas_rules": "Atlas — Regras de Negócio",
    "atlas_tech": "Atlas — Dependências Técnicas",
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def export_dir(project_root: Path, demand_id: str) -> Path:
    return Path(project_root) / "docs" / "now-u-see-me" / demand_id


def _inline(text: str) -> str:
    """Apply inline Markdown transforms; HTML-escapes literal text, preserves code spans."""
    parts = re.split(r"(`[^`]+`)", text)
    result = []
    for i, part in enumerate(parts):
        if i % 2 == 1:  # code span
            result.append(f"<code>{escape(part[1:-1])}</code>")
        else:
            s = escape(part)
            # links [text](url) — captures are already HTML-escaped at this point
            s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
            # bold+italic ***
            s = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", s)
            # bold **
            s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
            # italic * (single, not adjacent to another *)
            s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)
            # strikethrough ~~
            s = re.sub(r"~~(.+?)~~", r"<del>\1</del>", s)
            result.append(s)
    return "".join(result)


def _md_to_html(text: str) -> str:
    """Convert Markdown to an HTML fragment using regex transforms only. No external deps."""
    lines = text.splitlines()
    out: list[str] = []
    state = "normal"  # normal | code | ul | ol | table
    code_lang = ""
    code_lines: list[str] = []
    table_header: list[str] | None = None  # buffered first table row (before separator)
    para: list[str] = []

    def flush_para() -> None:
        if para:
            out.append(f"<p>{_inline(' '.join(para))}</p>")
            para.clear()

    def close_state() -> None:
        nonlocal state, code_lang, table_header
        if state == "code":
            lang_class = f' class="language-{escape(code_lang)}"' if code_lang else ""
            out.append(f"<pre><code{lang_class}>{escape(chr(10).join(code_lines))}</code></pre>")
            code_lines.clear()
            code_lang = ""
        elif state == "ul":
            out.append("</ul>")
        elif state == "ol":
            out.append("</ol>")
        elif state == "table":
            if table_header is not None:
                heads = "".join(f"<th>{_inline(c)}</th>" for c in table_header)
                out.append(
                    f'<div class="table-wrap"><table><thead><tr>{heads}</tr></thead>'
                    f"<tbody></tbody></table></div>"
                )
                table_header = None
            else:
                out.append("</tbody></table></div>")
        state = "normal"

    for line in lines:
        # Code fence ``` or ~~~
        if line.startswith("```") or line.startswith("~~~"):
            if state == "code":
                close_state()
            else:
                flush_para()
                if state != "normal":
                    close_state()
                state = "code"
                code_lang = line[3:].strip()
            continue

        if state == "code":
            code_lines.append(line)
            continue

        # ATX Header
        hm = re.match(r"^(#{1,6})\s+(.*)", line)
        if hm:
            flush_para()
            if state != "normal":
                close_state()
            level = len(hm.group(1))
            out.append(f"<h{level}>{_inline(hm.group(2).rstrip('#').rstrip())}</h{level}>")
            continue

        # Horizontal rule (3+ hyphens/asterisks/underscores, optionally spaced)
        if re.match(r"^([-*_] *){3,}$", line.strip()) and line.strip():
            flush_para()
            if state != "normal":
                close_state()
            out.append("<hr>")
            continue

        # Table row
        if "|" in line and line.lstrip().startswith("|"):
            stripped = line.strip().strip("|")
            cells = [c.strip() for c in stripped.split("|")]
            is_sep = bool(cells) and all(re.match(r"^:?-+:?$", c) for c in cells if c.strip())

            if is_sep:
                if state == "table" and table_header is not None:
                    heads = "".join(f"<th>{_inline(c)}</th>" for c in table_header)
                    out.append(
                        f'<div class="table-wrap"><table><thead><tr>{heads}</tr></thead><tbody>'
                    )
                    table_header = None
                continue

            flush_para()
            if state != "table":
                if state != "normal":
                    close_state()
                state = "table"
                table_header = cells
                continue

            # Already in table body
            if table_header is not None:
                # Second data row before separator: emit header first
                heads = "".join(f"<th>{_inline(c)}</th>" for c in table_header)
                out.append(
                    f'<div class="table-wrap"><table><thead><tr>{heads}</tr></thead><tbody>'
                )
                table_header = None
            row = "".join(f"<td>{_inline(c)}</td>" for c in cells)
            out.append(f"<tr>{row}</tr>")
            continue

        # Unordered list item
        ulm = re.match(r"^[ \t]*[-*+]\s+(.*)", line)
        if ulm:
            flush_para()
            if state == "table":
                close_state()
            if state == "ol":
                close_state()
            if state == "normal":
                out.append("<ul>")
                state = "ul"
            out.append(f"<li>{_inline(ulm.group(1))}</li>")
            continue

        # Ordered list item
        olm = re.match(r"^[ \t]*\d+[.)]\s+(.*)", line)
        if olm:
            flush_para()
            if state == "table":
                close_state()
            if state == "ul":
                close_state()
            if state == "normal":
                out.append("<ol>")
                state = "ol"
            out.append(f"<li>{_inline(olm.group(1))}</li>")
            continue

        # Blank line — close lists/tables, flush paragraph
        if not line.strip():
            flush_para()
            if state in ("ul", "ol", "table"):
                close_state()
            continue

        # Regular text
        if state != "normal":
            flush_para()
            close_state()
        para.append(line)

    flush_para()
    if state != "normal":
        close_state()

    return "\n".join(out)


_DOC_CSS = """\
  :root {
    --bg: var(--background, #0f1115);
    --fg: var(--foreground, #e6e8ee);
    --muted: var(--muted-foreground, #8b93a7);
    --link: var(--accent, #7c9cff);
    --line: var(--border, #2a2f3a);
    --panel: var(--card, #171a21);
    --code-bg: color-mix(in srgb, var(--fg) 5%, var(--panel));
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--fg);
    font: 15px/1.65 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  .page { max-width: 860px; margin: 0 auto; padding: 32px 20px 56px; }
  .prose { background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
    padding: 28px 32px; }
  h1 { margin: 0 0 20px; font-size: 24px; line-height: 1.3; overflow-wrap: anywhere; }
  h2 { margin: 32px 0 10px; font-size: 17px; padding-bottom: 6px;
    border-bottom: 1px solid var(--line); }
  h3 { margin: 24px 0 8px; font-size: 14px; color: var(--muted);
    text-transform: uppercase; letter-spacing: .6px; }
  h4, h5, h6 { margin: 16px 0 6px; font-size: 14px; }
  p { margin: 0 0 14px; }
  ul, ol { margin: 0 0 14px; padding-left: 24px; }
  li { margin-bottom: 4px; }
  a { color: var(--link); text-decoration: none; }
  a:hover { text-decoration: underline; }
  code { font-family: ui-monospace, "Cascadia Code", Consolas, monospace; font-size: 13px;
    background: var(--code-bg); border: 1px solid var(--line); border-radius: 4px;
    padding: 1px 5px; }
  pre { background: var(--code-bg); border: 1px solid var(--line); border-radius: 8px;
    padding: 14px 16px; overflow-x: auto; margin: 0 0 16px; }
  pre code { background: none; border: none; padding: 0; font-size: 13px; }
  hr { border: none; border-top: 1px solid var(--line); margin: 24px 0; }
  del { color: var(--muted); text-decoration: line-through; }
  strong { font-weight: 600; }
  .table-wrap { overflow-x: auto; margin: 0 0 16px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 7px 10px; border-bottom: 1px solid var(--line);
    white-space: nowrap; }
  th { color: var(--muted); font-size: 11px; text-transform: uppercase;
    letter-spacing: .5px; font-weight: 600; }
  tbody tr:last-child td { border-bottom: 0; }
  @media (max-width: 640px) {
    .page { padding: 16px 12px 36px; }
    .prose { padding: 18px 16px; }
    h1 { font-size: 20px; }
  }"""


def render_doc_html(kind: str, content: str) -> str:
    """Render a Markdown document as a self-contained HTML5 page (no CDN, no external deps)."""
    title = escape(_DOC_TITLES.get(kind, kind.upper()))
    body = _md_to_html(content)
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
{_DOC_CSS}
</style>
</head>
<body>
<main class="page">
  <article class="prose">
{body}
  </article>
</main>
</body>
</html>
"""


ATLAS_KINDS = ("atlas_rules", "atlas_tech")


def _atlas_cell(value) -> str:
    return mask(str(value)).replace("|", "\\|").replace("\n", " ").strip()


def render_atlas_markdown(store: Store, project_id: str, kind: str) -> str:
    """Render one project atlas (atlas_rules or atlas_tech) as pt-BR Markdown from SQLite.

    Defense-in-depth for FINDING-M16: every value is masked again on render, so rows persisted
    before atlas normalization masked secrets never leak into Markdown or HTML exports.
    """
    if kind not in ATLAS_KINDS:
        raise ValueError(f"unknown atlas kind: {kind}")
    row = store.conn.execute("SELECT name FROM projects WHERE id=?", (project_id,)).fetchone()
    name = mask(str(row["name"])) if row else project_id
    if kind == "atlas_rules":
        rows = store.conn.execute(
            "SELECT rule_id, text, source FROM atlas_rules WHERE project_id=? ORDER BY rule_id",
            (project_id,)).fetchall()
        lines = [f"# Atlas de Regras de Negócio — {name}", ""]
        if not rows:
            lines.append("Nenhuma regra registrada.")
        else:
            lines.append("## Regras de negócio")
            lines.append("")
            for r in rows:
                src = f" (`{mask(str(r['source']))}`)" if r["source"] else ""
                lines.append(f"- **{mask(str(r['rule_id']))}** — {mask(str(r['text']))}{src}")
        return "\n".join(lines) + "\n"
    rows = store.conn.execute(
        "SELECT name, kind, deps, last_seen_sha FROM atlas_tech WHERE project_id=? ORDER BY name",
        (project_id,)).fetchall()
    lines = [f"# Atlas de Dependências Técnicas — {name}", ""]
    if not rows:
        lines.append("Nenhum componente registrado.")
    else:
        lines.append("## Componentes")
        lines.append("")
        lines.append("| Componente | Tipo | Dependências | Última revisão (SHA) |")
        lines.append("|---|---|---|---|")
        for r in rows:
            try:
                deps = json.loads(r["deps"] or "[]")
            except (TypeError, ValueError):
                deps = []
            if not isinstance(deps, list):
                deps = []
            dep_txt = ", ".join(mask(str(d)) for d in deps) or "—"
            lines.append(f"| {_atlas_cell(r['name'])} | {_atlas_cell(r['kind'])} | "
                         f"{_atlas_cell(dep_txt)} | {_atlas_cell(r['last_seen_sha'] or '—')} |")
    return "\n".join(lines) + "\n"


def export(store: Store, demand_id: str, project_root: Path) -> list:
    out_dir = export_dir(project_root, demand_id)
    written = []
    for kind in HUMAN_KINDS:
        row = store.conn.execute("SELECT version, content, sha256 FROM documents WHERE demand_id=? AND kind=? "
                                 "ORDER BY version DESC LIMIT 1", (demand_id, kind)).fetchone()
        if not row:
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        p = out_dir / f"{kind}.md"
        header = f"<!-- nowuseeme: kind={kind} version={row['version']} sha256={row['sha256']} -->\n"
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(header + row["content"])
        written.append(p)
        # HTML export alongside .md — self-contained, no CDN, no external deps
        hp = out_dir / f"{kind}.html"
        with open(hp, "w", encoding="utf-8", newline="\n") as f:
            f.write(render_doc_html(kind, row["content"]))
        written.append(hp)
    # Project atlases are reused across demands: export the project's atlas even when this
    # demand has no atlas document of its own.
    prow = store.conn.execute("SELECT project_id FROM demands WHERE id=?", (demand_id,)).fetchone()
    if prow is not None:
        for kind in ATLAS_KINDS:
            if any(p.name == f"{kind}.md" for p in written):
                continue
            table = "atlas_rules" if kind == "atlas_rules" else "atlas_tech"
            has = store.conn.execute(f"SELECT 1 FROM {table} WHERE project_id=? LIMIT 1",
                                     (prow["project_id"],)).fetchone()
            if not has:
                continue
            body = render_atlas_markdown(store, prow["project_id"], kind)
            out_dir.mkdir(parents=True, exist_ok=True)
            p = out_dir / f"{kind}.md"
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(f"<!-- nowuseeme: kind={kind} version=0 sha256={_sha(body)} -->\n" + body)
            written.append(p)
            hp = out_dir / f"{kind}.html"
            with open(hp, "w", encoding="utf-8", newline="\n") as f:
                f.write(render_doc_html(kind, body))
            written.append(hp)
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "report.html"
    with open(report_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(report.render_html(report.compute(store, demand_id)))
    written.append(report_path)
    return written


def history_dir(project_root: Path, demand_id: str) -> Path:
    """Archive location for cycle snapshots: docs/now-u-see-me/history/<demand_id>/ (TRD AD-16)."""
    return Path(project_root) / "docs" / "now-u-see-me" / "history" / demand_id


def export_history(store: Store, demand_id: str | None = None) -> list:
    """Write stored cycle snapshots as files (prd.md, trd.md, report.html, decisions.json)."""
    sql = ("SELECT s.*, p.root FROM cycle_snapshots s "
           "JOIN demands d ON d.id=s.demand_id JOIN projects p ON p.id=d.project_id")
    args: tuple = ()
    if demand_id is not None:
        sql += " WHERE s.demand_id=?"
        args = (demand_id,)
    sql += " ORDER BY s.created_at, s.id"
    written = []
    for snap in store.conn.execute(sql, args).fetchall():
        out_dir = history_dir(Path(snap["root"]), snap["demand_id"])
        out_dir.mkdir(parents=True, exist_ok=True)
        entries = []
        if snap["prd_md"]:
            entries.append(("prd.md", snap["prd_md"]))
        if snap["trd_md"]:
            entries.append(("trd.md", snap["trd_md"]))
        if snap["report_html"]:
            entries.append(("report.html", snap["report_html"]))
        entries.append(("decisions.json", snap["decisions_json"] or "[]"))
        for name, content in entries:
            p = out_dir / name
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(content if content.endswith("\n") else content + "\n")
            written.append(p)
    return written


def scan_edits(store: Store, demand_id: str, project_root: Path, service) -> list:
    """Edited exports become new versions; edits on stale exports are reported, never applied."""
    notes = []
    out_dir = export_dir(project_root, demand_id)
    if not out_dir.exists():
        return notes
    for p in sorted(out_dir.glob("*.md")):
        text = p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        m = _HEADER.match(text)
        if not m:
            notes.append(f"{p.name}: header missing, ignored")
            continue
        body = text[m.end():]
        if _sha(body) == m.group("sha"):
            continue
        kind, version = m.group("kind"), int(m.group("version"))
        latest = store.conn.execute("SELECT max(version) FROM documents WHERE demand_id=? AND kind=?",
                                    (demand_id, kind)).fetchone()[0] or 0
        if version < latest:
            notes.append(f"{p.name}: edited from version {version} but version {latest} exists; not applied (conflict)")
            continue
        new_version = service.save_document(demand_id, kind, body, author="file-edit")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"<!-- nowuseeme: kind={kind} version={new_version} sha256={_sha(body)} -->\n" + body)
        notes.append(f"{p.name}: saved as version {new_version}")
    return notes
