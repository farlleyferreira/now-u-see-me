"""Write-ahead JSON journal: every write lands on disk as JSON before reaching SQLite.

Pure Python, no LLM. Files are written atomically (tmp + fsync + os.replace), replayed in order,
applied at most once (idempotency key) and quarantined when corrupted.
"""
from __future__ import annotations

import base64
import hashlib
import itertools
import json
import os
import shutil
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from .apply import ApplyError, apply
from .redact import mask
from .store import Store

_seq = itertools.count(1)


@dataclass
class ReplayResult:
    applied: int = 0
    skipped: int = 0
    quarantined: list = field(default_factory=list)
    results: dict = field(default_factory=dict)


def _encode(v):
    if isinstance(v, (bytes, bytearray)):
        return {"__b64__": base64.b64encode(bytes(v)).decode("ascii")}
    if isinstance(v, str):
        return mask(v)
    if isinstance(v, dict):
        return {k: _encode(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_encode(x) for x in v]
    return v


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def record(kind: str, ops: list, *, key: str | None = None, directory: Path | None = None) -> Path:
    directory = Path(directory or paths.journal_dir())
    directory.mkdir(parents=True, exist_ok=True)
    seq = next(_seq)
    ts = time.time_ns()
    entry = {"key": key or uuid.uuid4().hex, "kind": kind, "ts": ts, "seq": seq, "pid": os.getpid(),
             "ops": _encode(ops)}
    entry["sha256"] = _digest(entry)
    name = f"{ts:020d}-{os.getpid():07d}-{seq:06d}-{kind}.json"
    final = directory / name
    tmp = directory / (name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entry, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, final)
    return final


def _quarantine(p: Path, reason: str, result: ReplayResult) -> None:
    q = paths.quarantine_dir()
    q.mkdir(parents=True, exist_ok=True)
    target = q / p.name
    shutil.move(str(p), str(target))
    (q / (p.name + ".reason.txt")).write_text(reason, encoding="utf-8")
    result.quarantined.append(target)


def replay(store: Store, directory: Path | None = None) -> ReplayResult:
    directory = Path(directory or paths.journal_dir())
    result = ReplayResult()
    if not directory.exists():
        return result
    for p in sorted(directory.glob("*.json")):
        try:
            entry = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(entry, dict) or entry.get("sha256") != _digest(entry):
                raise ValueError("sha256 mismatch")
        except (ValueError, OSError) as exc:
            _quarantine(p, f"unreadable entry: {exc}", result)
            continue
        try:
            res = apply(store, entry)
        except (ApplyError, sqlite3.Error, KeyError, TypeError) as exc:
            _quarantine(p, f"apply failed: {exc}", result)
            continue
        result.results[entry["key"]] = res
        if res["skipped"]:
            result.skipped += 1
        else:
            result.applied += 1
        p.unlink()
    return result


def commit(store: Store, kind: str, ops: list, key: str | None = None) -> dict:
    """Journal then apply. Returns the apply result for this entry."""
    key = key or uuid.uuid4().hex
    record(kind, ops, key=key)
    res = replay(store)
    if key in res.results:
        return res.results[key]
    for q in res.quarantined:
        try:
            qkey = json.loads(q.read_text(encoding="utf-8")).get("key")
        except (ValueError, OSError):
            qkey = None
        if qkey == key:
            reason = (q.parent / (q.name + ".reason.txt")).read_text(encoding="utf-8")
            raise ApplyError(reason)
    raise ApplyError("entry not applied")
