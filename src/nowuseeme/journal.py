"""Write-ahead JSON journal: every write lands on disk as JSON before reaching SQLite.

Pure Python, no LLM. Files are written atomically (tmp + fsync + os.replace), applied at most once
(idempotency key, result stored by key) and quarantined only when corrupted or semantically invalid.
A busy/locked database never quarantines: the entry stays and is retried.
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
from .apply import ApplyError, TransientError, apply
from .store import Store

_seq = itertools.count(1)


class Conflict(Exception):
    """Our own entry violated a uniqueness/check constraint (e.g. a concurrent writer won)."""


@dataclass
class ReplayResult:
    applied: int = 0
    skipped: int = 0
    quarantined: list = field(default_factory=list)
    results: dict = field(default_factory=dict)
    pending: int = 0


def _encode(v):
    if isinstance(v, (bytes, bytearray)):
        return {"__b64__": base64.b64encode(bytes(v)).decode("ascii")}
    if isinstance(v, dict):
        return {k: _encode(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_encode(x) for x in v]
    return v


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def record(kind: str, ops: list, *, key: str | None = None, directory: Path | None = None) -> Path:
    """Callers mask free text before calling (see service.py); ids, paths and hashes are stored as given."""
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


def _quarantine(p: Path, reason: str, result: ReplayResult | None = None) -> Path | None:
    q = paths.quarantine_dir()
    q.mkdir(parents=True, exist_ok=True)
    target = q / p.name
    n = 1
    while target.exists():
        target = q / f"{p.stem}.{n}{p.suffix}"
        n += 1
    try:
        shutil.move(str(p), str(target))
    except FileNotFoundError:
        return None  # another process handled it
    (q / (target.name + ".reason.txt")).write_text(reason, encoding="utf-8")
    if result is not None:
        result.quarantined.append(target)
    return target


def _remove(p: Path) -> None:
    for _ in range(5):
        try:
            p.unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:  # Windows: another process may hold it open for a moment
            time.sleep(0.05)
    # leave it; replay is idempotent and skips it by key


def _load(p: Path) -> dict:
    entry = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(entry, dict) or entry.get("sha256") != _digest(entry):
        raise ValueError("sha256 mismatch")
    return entry


def replay(store: Store, directory: Path | None = None) -> ReplayResult:
    directory = Path(directory or paths.journal_dir())
    result = ReplayResult()
    if not directory.exists():
        return result
    for p in sorted(directory.glob("*.json")):
        try:
            entry = _load(p)
        except FileNotFoundError:
            continue  # handled by a concurrent process
        except (ValueError, OSError) as exc:
            _quarantine(p, f"unreadable entry: {exc}", result)
            continue
        try:
            res = apply(store, entry)
        except TransientError:
            result.pending += 1
            break  # keep order: stop here, retry on the next replay
        except (ApplyError, sqlite3.Error, KeyError, TypeError) as exc:
            _quarantine(p, f"apply failed: {exc}", result)
            continue
        result.results[entry["key"]] = res
        if res["skipped"]:
            result.skipped += 1
        else:
            result.applied += 1
        _remove(p)
    return result


def commit(store: Store, kind: str, ops: list, key: str | None = None) -> dict:
    """Journal then apply *this* entry only. Other pending entries are left to replay().

    Raises Conflict when the entry itself violates a constraint (it is discarded, nothing changed),
    TransientError when the database is busy (the entry stays on disk and is applied later).
    """
    key = key or uuid.uuid4().hex
    p = record(kind, ops, key=key)
    entry = _load(p)
    try:
        res = apply(store, entry)
    except sqlite3.IntegrityError as exc:
        _remove(p)
        raise Conflict(str(exc)) from exc
    except ApplyError as exc:
        _quarantine(p, f"apply failed: {exc}")
        raise
    _remove(p)
    return res
