"""Export human-readable documents into the project and re-import operator edits."""
from __future__ import annotations

import hashlib
import json
import re
from html import escape
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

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


_SAFE_HREF = re.compile(r"^(https?://|mailto:|#|/|\./|\.\./|[A-Za-z0-9_\-][^:]*$)", re.IGNORECASE)


def _link(m: re.Match) -> str:
    """FINDING-M7/L15: only http(s)/mailto/relative links become anchors; javascript:, data: and other
    schemes are rendered as plain text."""
    label, url = m.group(1), m.group(2).strip()
    if _SAFE_HREF.match(url.replace("&amp;", "&")):
        return f'<a href="{url}">{label}</a>'
    return f"{label} ({url})"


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
            s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link, s)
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


_ATLAS_DRAWIO_TITLES = {
    "atlas_rules": "Atlas — Regras de Negócio",
    "atlas_tech": "Atlas — Dependências Técnicas",
}
_DRAWIO_COLS = 2
_DRAWIO_MAX_BOXES = 1000
_DRAWIO_BOX_W = 280
_DRAWIO_BOX_H = 120
_DRAWIO_GAP_X = 40
_DRAWIO_GAP_Y = 40
_DRAWIO_MARGIN = 40


def _xml_escape(value) -> str:
    """Escape text for XML attributes and strip characters illegal in XML 1.0."""
    cleaned = "".join(
        ch for ch in str(value)
        if ch in "\t\n\r" or (0x20 <= ord(ch) <= 0xD7FF) or (0xE000 <= ord(ch) <= 0xFFFD)
        or (0x10000 <= ord(ch) <= 0x10FFFF))
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    text = xml_escape(cleaned, {'"': "&quot;"})
    return text.replace("\n", "&#10;")


def _split_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def _atlas_drawio_entries(kind: str, content: str) -> list[tuple[str, str]]:
    """Parse the atlas Markdown into (title, description) boxes for the .drawio diagram."""
    entries: list[tuple[str, str]] = []
    if kind == "atlas_rules":
        for line in content.splitlines():
            m = re.match(r"^\s*[-*]\s+\*\*(.+?)\*\*\s+[—-]\s*(.*)$", line)
            if m:
                entries.append((mask(m.group(1).strip()), mask(m.group(2).strip())))
        return entries
    for line in content.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = _split_table_row(line)
        if not cells or all(re.match(r"^:?-+:?$", c) for c in cells if c):
            continue
        if cells[0] == "Componente":
            continue
        name = cells[0]
        cell_kind = cells[1] if len(cells) > 1 else ""
        deps = cells[2] if len(cells) > 2 else ""
        sha = cells[3] if len(cells) > 3 else ""
        desc = f"Tipo: {cell_kind}\nDependências: {deps}\nÚltima revisão (SHA): {sha}"
        entries.append((mask(name), mask(desc)))
    return entries


def render_atlas_drawio(kind: str, content: str) -> str:
    """Render one project atlas as a self-contained .drawio (mxfile/mxGraphModel) diagram.

    One page per atlas kind with one box per entry (title/name + description). No external deps.
    """
    if kind not in ATLAS_KINDS:
        raise ValueError(f"unknown atlas kind: {kind}")
    title = _ATLAS_DRAWIO_TITLES[kind]
    entries = _atlas_drawio_entries(kind, content)
    if len(entries) > _DRAWIO_MAX_BOXES:  # FINDING-L29: bounded diagram size
        hidden = len(entries) - _DRAWIO_MAX_BOXES
        entries = entries[:_DRAWIO_MAX_BOXES] + [("…", f"+{hidden} entradas omitidas; veja o .md")]
    if not entries:
        placeholder = "Nenhuma regra registrada." if kind == "atlas_rules" else "Nenhum componente registrado."
        entries = [("—", placeholder)]
    cells = []
    for i, (name, desc) in enumerate(entries):
        col = i % _DRAWIO_COLS
        row = i // _DRAWIO_COLS
        x = _DRAWIO_MARGIN + col * (_DRAWIO_BOX_W + _DRAWIO_GAP_X)
        y = _DRAWIO_MARGIN + row * (_DRAWIO_BOX_H + _DRAWIO_GAP_Y)
        value = f"{name}\n{desc}" if desc else name
        cells.append(
            f'<mxCell id="entry-{i + 1}" value="{_xml_escape(value)}" '
            'style="rounded=1;whiteSpace=wrap;html=0;" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{_DRAWIO_BOX_W}" height="{_DRAWIO_BOX_H}" as="geometry"/>'
            '</mxCell>')
    cell_xml = "".join(f"        {c}\n" for c in cells)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mxfile host="app.diagrams.net" type="device">\n'
        f'  <diagram id="{_xml_escape(kind)}" name="{_xml_escape(title)}">\n'
        '    <mxGraphModel dx="800" dy="600" grid="1" gridSize="10" guides="1" tooltips="1" '
        'connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="850" pageHeight="1100" '
        'math="0" shadow="0">\n'
        '      <root>\n'
        '        <mxCell id="0"/>\n'
        '        <mxCell id="1" parent="0"/>\n'
        f'{cell_xml}'
        '      </root>\n'
        '    </mxGraphModel>\n'
        '  </diagram>\n'
        '</mxfile>\n'
    )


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
        if kind in ATLAS_KINDS:
            dp = out_dir / f"{kind}.drawio"
            with open(dp, "w", encoding="utf-8", newline="\n") as f:
                f.write(render_atlas_drawio(kind, row["content"]))
            written.append(dp)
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
            dp = out_dir / f"{kind}.drawio"
            with open(dp, "w", encoding="utf-8", newline="\n") as f:
                f.write(render_atlas_drawio(kind, body))
            written.append(dp)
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


_AGENTS_MD_MARKER_BEGIN = "<!-- BEGIN: nowuseeme-project-context -->"
_AGENTS_MD_MARKER_END = "<!-- END: nowuseeme-project-context -->"


def _md_cell(text) -> str:
    """FINDING-L34: database text placed inside the AGENTS.md block can never close the block early
    (HTML comment markers), break a table row ('|', newlines) or carry a secret (mask)."""
    s = mask(str(text or "")).replace("\r", " ").replace("\n", " ")
    s = s.replace("<!--", "&lt;!--").replace("-->", "--&gt;").replace("|", "\\|")
    return s.strip() or "—"


def _safe_root(project_root: Path) -> Path:
    """FINDING-L35/L18/L30: export roots are canonicalized and must be existing directories."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"project root is not a directory: {root}")
    return root


def _refuse_symlink(target: Path) -> None:
    if target.is_symlink():
        raise ValueError(f"refusing to write through a symlink: {target}")


def _project_context_block(store: Store, project_id: str) -> str:
    """Generate the nowuseeme-project-context block content (without the markers themselves)."""
    c = store.conn
    proj = c.execute("SELECT name, root FROM projects WHERE id=?", (project_id,)).fetchone()
    name = _md_cell(proj["name"] if proj else project_id)

    demands = c.execute(
        "SELECT id, title, track, phase, status FROM demands WHERE project_id=? ORDER BY created_at",
        (project_id,)).fetchall()

    # Build demand table rows
    demand_lines = []
    demand_lines.append("| ID | Título | Trilha | Fase | Status |")
    demand_lines.append("|---|---|---|---|---|")
    if demands:
        for d in demands:
            demand_lines.append(
                f"| `{_md_cell(d['id'])}` | {_md_cell(d['title'])} "
                f"| {_md_cell(d['track'])} | {_md_cell(d['phase'])} | {_md_cell(d['status'])} |")
    else:
        demand_lines.append("| — | Nenhuma demanda | — | — | — |")

    # Atlas summary
    rules_count = c.execute(
        "SELECT count(*) FROM atlas_rules WHERE project_id=?", (project_id,)).fetchone()[0]
    tech_count = c.execute(
        "SELECT count(*) FROM atlas_tech WHERE project_id=?", (project_id,)).fetchone()[0]

    lines = [
        f"# Now U See Me — Contexto do Projeto: {name}",
        "",
        "> Bloco gerado automaticamente por `now-u-see-me export-agents-md`.",
        "> Não edite este bloco manualmente — ele será sobrescrito na próxima exportação.",
        "",
        "## Demandas",
        "",
    ]
    lines.extend(demand_lines)
    lines.extend([
        "",
        "## Atlas",
        "",
        f"- Regras de negócio: {rules_count} regra(s)",
        f"- Dependências técnicas: {tech_count} componente(s)",
        "",
        "## Comandos principais",
        "",
        "```",
        "now-u-see-me status                            # listar demandas",
        "now-u-see-me report <demand_id>                # relatório de ciclo",
        "now-u-see-me health [--project <project_id>]   # página de saúde HTML",
        "now-u-see-me export <demand_id> --root <root>  # exportar documentos",
        "now-u-see-me board                             # abrir o quadro",
        "now-u-see-me doctor [--fix]                    # diagnóstico da instalação",
        "```",
        "",
    ])
    return "\n".join(lines)


def export_agents_md(store: Store, project_id: str, project_root: Path,
                     check: bool = False) -> list[str]:
    """Write (or update) the nowuseeme-project-context block in AGENTS.md at project_root.

    If AGENTS.md does not exist, it is created with only the marked block.
    If it exists, the content inside the markers is replaced; content outside the markers
    is left untouched. If the markers are absent, the block is appended.
    With check=True: return the diff as a string instead of writing; raise ValueError if stale.
    Returns list of human-readable notes.
    """
    project_root = _safe_root(project_root)
    target = project_root / "AGENTS.md"
    _refuse_symlink(target)
    block_content = _project_context_block(store, project_id)
    new_block = f"{_AGENTS_MD_MARKER_BEGIN}\n{block_content}\n{_AGENTS_MD_MARKER_END}\n"

    if not target.exists():
        if check:
            raise ValueError(f"{target} does not exist; run export-agents-md to generate it")
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_block)
        return [f"AGENTS.md created at {target}"]

    existing = target.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    begin_pos = existing.find(_AGENTS_MD_MARKER_BEGIN)
    end_pos = existing.find(_AGENTS_MD_MARKER_END)

    if begin_pos >= 0 and end_pos > begin_pos:
        # Replace content between (and including) the markers
        end_full = end_pos + len(_AGENTS_MD_MARKER_END)
        updated = existing[:begin_pos] + new_block + existing[end_full:].lstrip("\n")
        # Preserve trailing newline
        if not updated.endswith("\n"):
            updated += "\n"
    else:
        # Append block (no existing markers)
        updated = (existing.rstrip("\n") + "\n\n" + new_block)

    if check:
        current_block_start = existing.find(_AGENTS_MD_MARKER_BEGIN)
        current_block_end = existing.find(_AGENTS_MD_MARKER_END)
        if current_block_start >= 0 and current_block_end > current_block_start:
            current_block = existing[current_block_start:current_block_end + len(_AGENTS_MD_MARKER_END)]
        else:
            current_block = ""
        if current_block.strip() != new_block.strip():
            raise ValueError(
                f"{target} project-context block is stale; run `now-u-see-me export-agents-md` to update")
        return [f"{target}: context block is up to date"]

    with open(target, "w", encoding="utf-8", newline="\n") as f:
        f.write(updated)
    return [f"AGENTS.md context block written at {target}"]


def health_dir(project_root: Path) -> Path:
    """Location for the project-level health page: docs/now-u-see-me/health.html."""
    return Path(project_root) / "docs" / "now-u-see-me"


def export_health(store: Store, project_root: Path, project_id: str | None = None) -> list:
    """Write health.html to docs/now-u-see-me/ at project_root.

    project_id=None → aggregates all projects (global view).
    Returns list of Path objects written.
    """
    health_data = report.compute_project_health(store, project_id)
    out_dir = health_dir(_safe_root(project_root))
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "health.html"
    _refuse_symlink(p)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(report.render_health_html(health_data))
    return [p]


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
