"""Mechanical verification of agent claims. No LLM: only what code can check.

A claim's ``ref`` is free text written by an agent. It may hold one reference (``app.py:3``) or several
(``service.py:285-307; cli.py:67-70,268-273 @ 1a2b3c4``, ``<sha>:src/x.py:20,43``, ``evd_...``). Every
reference found is checked: a claim is *verified* only when every reference checks out, *contradicted* when
any reference is wrong, and *unverifiable* when nothing in it can be checked mechanically.
"""
from __future__ import annotations

import re
import subprocess
import zlib
from collections import Counter
from pathlib import Path

from . import journal
from .store import Store, now

_HEX = r"[0-9a-f]{7,40}"
# path:lines, optionally pinned to a commit as <sha>:path:lines or path:lines@<sha>.
_FILE_TOKEN = re.compile(
    rf"(?:(?<![\w/.])(?P<sha1>{_HEX}):)?"
    r"(?P<path>[A-Za-z0-9_][A-Za-z0-9_.\-/\\]*\.[A-Za-z0-9]+)"
    r":(?P<lines>\d+(?:-\d+)?(?:,\s?\d+(?:-\d+)?)*)"
    rf"(?:\s?@\s?(?P<sha2>{_HEX})\b)?")
_SHA_TOKEN = re.compile(rf"(?<![\w/.:@-])(?P<sha>{_HEX})(?![\w])")
# path@<sha> without lines: the file must exist at that commit.
_PATH_AT_SHA = re.compile(rf"(?<![\w/.])(?P<path>[A-Za-z0-9_.][A-Za-z0-9_.\-/\\]*\.[A-Za-z0-9]+)\s?@\s?(?P<sha>{_HEX})(?![\w])")
_ID_TOKEN = re.compile(r"\b(?P<kind>evd|crt|tas|epi)_[0-9a-f]{12}\b")
_ID_TABLE = {"evd": "evidence", "crt": "criteria", "tas": "cards", "epi": "cards"}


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


def _looks_like_sha(s: str) -> bool:
    """A bare hex word counts as a commit when it is a valid short/full SHA; a 7-digit or 40-digit hex prefix
    can legitimately be all digits (no letters), so length 7 and 40 are always accepted."""
    if not re.fullmatch(r"[0-9a-f]{7,40}", s):
        return False
    return any(ch.isdigit() for ch in s) and (any(ch.isalpha() for ch in s) or len(s) in (7, 40))


def _line_ranges(spec: str):
    for part in spec.replace(" ", "").split(","):
        a, _, b = part.partition("-")
        yield int(a), int(b or a)


def _text(out) -> str:
    return out.decode("utf-8", "replace") if isinstance(out, bytes) else (out or "")


class _Repo:
    """Cached access to the project's files, in the working tree or at a given commit."""

    def __init__(self, root: Path, git):
        self.root = root.resolve()
        self.git = git
        self._trees: dict = {}
        self._commits: dict = {}

    def _run(self, args):
        try:
            return self.git(["git", "-C", str(self.root), *args], capture_output=True)
        except (OSError, ValueError):
            return None

    def commit_exists(self, sha: str) -> bool:
        if sha not in self._commits:
            r = self._run(["cat-file", "-e", f"{sha}^{{commit}}"])
            self._commits[sha] = bool(r is not None and r.returncode == 0)
        return self._commits[sha]

    def _names(self, sha: str | None) -> list:
        key = sha or ""
        if key not in self._trees:
            r = self._run(["ls-tree", "-r", "--name-only", sha] if sha else ["ls-files"])
            out = _text(r.stdout) if r is not None and r.returncode == 0 else ""
            self._trees[key] = [n.strip() for n in out.splitlines() if n.strip()]
        return self._trees[key]

    def _match(self, path: str, sha: str | None) -> str | None:
        """Repository path for an agent-written path: exact, relative to src/, or a unique suffix."""
        p = path.replace("\\", "/")
        while p.startswith("./"):
            p = p[2:]
        names = self._names(sha)
        for cand in (p, "src/nowuseeme/" + p, "src/" + p):
            if cand in names:
                return cand
        hits = [n for n in names if n.endswith("/" + p)]
        return hits[0] if len(hits) == 1 else None

    def line_count(self, path: str, sha: str | None) -> int | None:
        if sha:
            if not self.commit_exists(sha):
                return None
            rel = self._match(path, sha)
            r = self._run(["show", f"{sha}:{rel}"]) if rel else None
            if r is None or r.returncode != 0:
                return None
            data = r.stdout if isinstance(r.stdout, bytes) else (r.stdout or "").encode("utf-8")
            return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
        candidate = (self.root / path).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError:
            return None
        if not candidate.is_file():
            rel = self._match(path, None)
            if rel is None or not (self.root / rel).is_file():
                return None
            candidate = self.root / rel
        with open(candidate, encoding="utf-8", errors="replace") as f:
            return sum(1 for _ in f)


def _check_refs(store, demand_id, repo: _Repo, ref: str) -> tuple[int, int]:
    """(checked, failed) over every reference found in ``ref``."""
    checked = failed = 0
    spans = []
    for m in _FILE_TOKEN.finditer(ref):
        spans.append(m.span())
        n = repo.line_count(m.group("path"), m.group("sha1") or m.group("sha2"))
        checked += 1
        if n is None or not all(1 <= a <= b <= n for a, b in _line_ranges(m.group("lines"))):
            failed += 1
    rest = "".join(" " if any(a <= i < b for a, b in spans) else ch for i, ch in enumerate(ref))
    spans2 = []
    for m in _PATH_AT_SHA.finditer(rest):
        if not _looks_like_sha(m.group("sha")):
            continue
        spans2.append(m.span())
        checked += 1
        sha = m.group("sha")
        failed += 0 if repo.commit_exists(sha) and repo._match(m.group("path"), sha) else 1
    rest = "".join(" " if any(a <= i < b for a, b in spans2) else ch for i, ch in enumerate(rest))
    for m in _SHA_TOKEN.finditer(rest):
        if _looks_like_sha(m.group("sha")):
            checked += 1
            failed += 0 if repo.commit_exists(m.group("sha")) else 1
    for m in _ID_TOKEN.finditer(rest):
        table = _ID_TABLE[m.group("kind")]  # fixed table names, never user text
        row = store.conn.execute(f"SELECT 1 FROM {table} WHERE id=? AND demand_id=?", (m.group(0), demand_id)).fetchone()
        checked += 1
        failed += 0 if row else 1
    return checked, failed


def _verdict(store, demand_id, repo: _Repo, kind: str, ref: str) -> str:
    ref = ref.strip()
    if not ref:
        return "no_evidence"
    if kind == "commit" and re.fullmatch(_HEX, ref):
        return "verified" if repo.commit_exists(ref) else "contradicted"
    if kind == "criterion" and re.fullmatch(r"crt_\w+", ref):
        row = store.conn.execute("SELECT 1 FROM criteria WHERE id=? AND demand_id=?", (ref, demand_id)).fetchone()
        return "verified" if row else "contradicted"
    checked, failed = _check_refs(store, demand_id, repo, ref)
    if checked:
        return "contradicted" if failed else "verified"
    if kind == "test":
        return _test_verdict(store, demand_id, ref)
    if kind in ("file_line", "commit", "criterion"):
        return "contradicted"  # a checkable kind that carries nothing checkable
    return "unverifiable"


def verify(store: Store, demand_id: str, project_root: Path, git=subprocess.run) -> dict:
    repo = _Repo(Path(project_root), git)
    counts: Counter = Counter()
    ops = []
    t = now()
    for row in store.conn.execute("SELECT id, kind, ref FROM claims WHERE demand_id=?", (demand_id,)).fetchall():
        v = _verdict(store, demand_id, repo, row["kind"], row["ref"] or "")
        counts[v] += 1
        ops.append({"op": "update", "table": "claims", "set": {"verdict": v, "checked_at": t}, "where": {"id": row["id"]}})
    if ops:
        journal.commit(store, "claim_verdicts", ops)
    return dict(counts)
