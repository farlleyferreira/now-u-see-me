"""Consistent SQLite backups with integrity check, SHA-256 and rotation (keep N)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

KEEP = 3


def _sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _stamp(p: Path) -> int:
    for part in p.stem.split("-"):
        if len(part) == 20 and part.isdigit():
            return int(part)
    return p.stat().st_mtime_ns


def _files(dest_dir: Path) -> list:
    """Backups ordered oldest → newest by the nanosecond stamp in their name (fallback: mtime)."""
    return sorted(Path(dest_dir).glob("nowuseeme-*.db"), key=_stamp)


def create(store_path: Path, dest_dir: Path, keep: int = KEEP, reason: str = "manual",
           protect: Path | None = None) -> Path:
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"nowuseeme-{time.time_ns():020d}-{reason}.db"
    src = sqlite3.connect(str(store_path), timeout=30)
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        dst.close()
        src.close()
    if not ok:
        target.unlink(missing_ok=True)
        raise RuntimeError("backup failed integrity check; discarded")
    Path(str(target) + ".sha256").write_text(_sha_file(target), encoding="utf-8")
    removed = _rotate(dest_dir, keep, protect={target} | ({Path(protect)} if protect else set()))
    if removed:
        _log_rotation(store_path, removed)
    return target


def list_backups(dest_dir: Path) -> list:
    out = []
    for p in _files(dest_dir):
        sha_file = Path(str(p) + ".sha256")
        out.append({"path": p, "size": p.stat().st_size,
                    "sha256": sha_file.read_text(encoding="utf-8").strip() if sha_file.exists() else None})
    return out


def _rotate(dest_dir: Path, keep: int, protect: set) -> list:
    files = _files(dest_dir)
    protected = {p.resolve() for p in protect}
    candidates = [p for p in files if p.resolve() not in protected]
    removed = []
    for p in candidates[:max(0, len(files) - keep)]:
        p.unlink()
        Path(str(p) + ".sha256").unlink(missing_ok=True)
        removed.append(p.name)
    return removed


def _log_rotation(store_path: Path, removed: list) -> None:
    con = sqlite3.connect(str(store_path), timeout=30, isolation_level=None)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("INSERT INTO deletions(ordered_by_message, executed_by, scope, count, created_at) "
                    "VALUES(NULL,'backup-rotation',?,?,?)", (json.dumps({"backups": removed}), len(removed), time.time()))
        con.execute("COMMIT")
    except sqlite3.Error:
        pass
    finally:
        con.close()


def restore(backup_file: Path, store_path: Path, dest_dir: Path) -> Path | None:
    backup_file = Path(backup_file)
    if not backup_file.is_file():
        raise RuntimeError(f"backup not found: {backup_file}")
    sha_file = Path(str(backup_file) + ".sha256")
    if not sha_file.exists():
        raise RuntimeError("backup has no .sha256 file; refusing to restore an unverified backup")
    if sha_file.read_text(encoding="utf-8").strip() != _sha_file(backup_file):
        raise RuntimeError("backup sha256 mismatch; not restored")
    src = sqlite3.connect(f"file:{backup_file.as_posix()}?mode=ro", uri=True)  # opened before any rotation
    try:
        if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("backup failed integrity check; not restored")
        safety = None
        if Path(store_path).exists():
            safety = create(store_path, dest_dir, keep=KEEP, reason="pre-restore", protect=backup_file)
        dst = sqlite3.connect(str(store_path), timeout=30)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return safety
