"""Guard: the test suite must never touch the real data directory.

The snapshot is taken when this module is imported (test discovery imports every module
before running) and compared in the last test by name ordering (zz_).

The real installation may be live while tests run (runtime hooks, MCP servers, the board), so SQLite's own
files and runtime logs are compared by name only; everything else (journal entries, backups, exports) must be
byte-for-byte unchanged, and the real database must not contain anything created from a test's temp folder.
"""
import os
import sqlite3
import unittest
from pathlib import Path

LIVE = {"nowuseeme.db", "nowuseeme.db-wal", "nowuseeme.db-shm", "board.json"}


def _real_default_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        return Path(base) / "nowuseeme" if base else Path.home() / ".nowuseeme"
    return Path.home() / ".nowuseeme"


def _snapshot(p: Path):
    if not p.exists():
        return None
    out = []
    for f in p.rglob("*"):
        if f.is_file() and not (f.name in LIVE or f.suffix == ".log"):
            out.append((str(f.relative_to(p)), f.stat().st_size, f.stat().st_mtime_ns))
    return sorted(out)


_REAL = _real_default_dir()
_BEFORE = _snapshot(_REAL)


class ZzGuardTest(unittest.TestCase):
    def test_zz_real_home_untouched(self):
        self.assertEqual(_snapshot(_REAL), _BEFORE, f"tests modified the real data dir {_REAL}")
        db = _REAL / "nowuseeme.db"
        if not db.exists():
            return
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            roots = [r[0] for r in con.execute("SELECT root FROM projects")]
        except sqlite3.Error:
            roots = []
        finally:
            con.close()
        leaked = [r for r in roots if "nusm-test-" in r]  # TempHome folders (tests/support.py)
        self.assertEqual(leaked, [], "a test wrote a project into the real database")


if __name__ == "__main__":
    unittest.main()
