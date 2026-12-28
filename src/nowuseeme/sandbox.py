"""Disposable sandbox: create a fresh NUSM_HOME, run a verification, delete on exit.

Usage as context manager:

    with SandboxHome() as home:
        # os.environ["NUSM_HOME"] == str(home)
        result = subprocess.run(["now-u-see-me", "status"], ...)

Usage from CLI:

    now-u-see-me sandbox -- python -m pytest tests/test_foo.py

The sandbox folder is always deleted, even on exception.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path


_PREFIX = "nusm-test-"


class SandboxHome:
    """Context manager that creates a temporary NUSM_HOME and deletes it on exit."""

    def __init__(self):
        self._path: Path | None = None
        self._prev_nusm_home: str | None = None

    def __enter__(self) -> Path:
        self._prev_nusm_home = os.environ.get("NUSM_HOME")
        self._path = Path(tempfile.mkdtemp(prefix=_PREFIX))
        os.environ["NUSM_HOME"] = str(self._path)
        return self._path

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            if self._path and self._path.exists():
                shutil.rmtree(self._path, ignore_errors=True)
        finally:
            if self._prev_nusm_home is None:
                os.environ.pop("NUSM_HOME", None)
            else:
                os.environ["NUSM_HOME"] = self._prev_nusm_home
        return False  # never suppress the exception


@contextmanager
def sandbox_home():
    """Functional alias for SandboxHome as a @contextmanager."""
    with SandboxHome() as p:
        yield p


def run_in_sandbox(cmd: list[str]) -> int:
    """Run *cmd* inside a fresh sandbox and return its exit code."""
    import subprocess

    with SandboxHome():
        result = subprocess.run(cmd)  # noqa: S603
        return result.returncode
