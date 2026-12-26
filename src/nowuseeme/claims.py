"""Mechanical verification of agent claims. No LLM: only what code can check."""
from __future__ import annotations

import re
import subprocess
import zlib
from collections import Counter
from pathlib import Path

from . import journal
from .store import Store, now

_FILE_LINE = re.compile(r"^(?P<path>.+?):(?P<line>\d+)$")


def _test_verdict(store: Store, demand_id: str, ref: str) -> str:
    rows = store.conn.execute("SELECT data FROM evidence WHERE demand_id=? AND kind='test_result' ORDER BY created_at",
                              (demand_id,)).fetchall()
    verdict = "unverifiable"
    pat = re.compile(rf"\b{re.escape(ref)}\b\s*[:=-]?\s*(passed|failed)", re.IGNORECASE)
    for (blob,) in rows:
        m = pat.search(zlib.decompress(blob).decode("utf-8", "replace"))
        if m:
            verdict = "verified" if m.group(1).lower() == "passed" else "contradicted"
    return verdict


def _verdict(store, demand_id, root: Path, kind: str, ref: str, git) -> str:
    if not ref:
        return "no_evidence"
    if kind == "file_line":
        m = _FILE_LINE.match(ref.strip())
        if not m:
            return "contradicted"
        p = (root / m.group("path")).resolve()
        try:
            p.relative_to(root.resolve())
        except ValueError:
            return "contradicted"
        if not p.is_file():
            return "contradicted"
        with open(p, encoding="utf-8", errors="replace") as f:
            n = sum(1 for _ in f)
        return "verified" if 1 <= int(m.group("line")) <= n else "contradicted"
    if kind == "commit":
        r = git(["git", "-C", str(root), "cat-file", "-e", f"{ref}^{{commit}}"], capture_output=True)
        return "verified" if r.returncode == 0 else "contradicted"
    if kind == "criterion":
        row = store.conn.execute("SELECT 1 FROM criteria WHERE id=? AND demand_id=?", (ref, demand_id)).fetchone()
        return "verified" if row else "contradicted"
    if kind == "test":
        return _test_verdict(store, demand_id, ref)
    return "unverifiable"


def verify(store: Store, demand_id: str, project_root: Path, git=subprocess.run) -> dict:
    root = Path(project_root)
    counts: Counter = Counter()
    ops = []
    t = now()
    for row in store.conn.execute("SELECT id, kind, ref FROM claims WHERE demand_id=?", (demand_id,)).fetchall():
        v = _verdict(store, demand_id, root, row["kind"], row["ref"] or "", git)
        counts[v] += 1
        ops.append({"op": "update", "table": "claims", "set": {"verdict": v, "checked_at": t}, "where": {"id": row["id"]}})
    if ops:
        journal.commit(store, "claim_verdicts", ops)
    return dict(counts)
