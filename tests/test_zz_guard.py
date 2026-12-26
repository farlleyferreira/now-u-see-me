"""Guard: the test suite must never touch the real data directory.

The snapshot is taken when this module is imported (test discovery imports every module
before running) and compared in the last test by name ordering (zz_).
"""
import os
import unittest
from pathlib import Path


def _real_default_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        return Path(base) / "nowuseeme" if base else Path.home() / ".nowuseeme"
    return Path.home() / ".nowuseeme"


def _snapshot(p: Path):
    if not p.exists():
        return None
    return sorted((str(f.relative_to(p)), f.stat().st_size, f.stat().st_mtime_ns) for f in p.rglob("*") if f.is_file())


_REAL = _real_default_dir()
_BEFORE = _snapshot(_REAL)


class ZzGuardTest(unittest.TestCase):
    def test_zz_real_home_untouched(self):
        self.assertEqual(_snapshot(_REAL), _BEFORE, f"tests modified the real data dir {_REAL}")


if __name__ == "__main__":
    unittest.main()
