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


def create(store_path: Path, dest_dir: Path, keep: int = KEEP, reason: str = "manual") -> Path:
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000:06d}"
    target = dest_dir / f"nowuseeme-{stamp}-{reason}.db"
    src = sqlite3.connect(str(store_path))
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
    removed = _rotate(dest_dir, keep)
    if removed:
        _log_rotation(store_path, removed)
    return target


def list_backups(dest_dir: Path) -> list:
    dest_dir = Path(dest_dir)
    out = []
    for p in sorted(dest_dir.glob("nowuseeme-*.db")):
        sha_file = Path(str(p) + ".sha256")
        out.append({"path": p, "size": p.stat().st_size,
                    "sha256": sha_file.read_text(encoding="utf-8").strip() if sha_file.exists() else None})
    return out


def _rotate(dest_dir: Path, keep: int) -> list:
    files = sorted(dest_dir.glob("nowuseeme-*.db"))
    removed = []
    for p in files[:-keep] if len(files) > keep else []:
        p.unlink()
        Path(str(p) + ".sha256").unlink(missing_ok=True)
        removed.append(p.name)
    return removed


def _log_rotation(store_path: Path, removed: list) -> None:
    con = sqlite3.connect(str(store_path))
    try:
        with con:
            con.execute("INSERT INTO deletions(ordered_by_message, executed_by, scope, count, created_at) "
                        "VALUES(NULL,'backup-rotation',?,?,?)", (json.dumps({"backups": removed}), len(removed), time.time()))
    except sqlite3.Error:
        pass
    finally:
        con.close()


def restore(backup_file: Path, store_path: Path, dest_dir: Path) -> Path | None:
    backup_file = Path(backup_file)
    sha_file = Path(str(backup_file) + ".sha256")
    if sha_file.exists() and sha_file.read_text(encoding="utf-8").strip() != _sha_file(backup_file):
        raise RuntimeError("backup sha256 mismatch; not restored")
    safety = create(store_path, dest_dir, keep=KEEP + 1, reason="pre-restore") if Path(store_path).exists() else None
    src = sqlite3.connect(str(backup_file))
    dst = sqlite3.connect(str(store_path))
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return safety
