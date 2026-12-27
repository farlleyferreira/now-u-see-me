"""Export human-readable documents into the project and re-import operator edits."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import report
from .store import Store

HUMAN_KINDS = ("prd", "trd", "threat", "atlas_rules", "atlas_tech", "summary")
_HEADER = re.compile(r"^<!-- nowuseeme: kind=(?P<kind>\S+) version=(?P<version>\d+) sha256=(?P<sha>[0-9a-f]{64}) -->\n")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def export_dir(project_root: Path, demand_id: str) -> Path:
    return Path(project_root) / "docs" / "now-u-see-me" / demand_id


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
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "report.html"
    with open(report_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(report.render_html(report.compute(store, demand_id)))
    written.append(report_path)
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
