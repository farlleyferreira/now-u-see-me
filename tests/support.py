import os
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"


class TempHome(unittest.TestCase):
    """Isolate every test in a fresh NUSM_HOME so the real data dir is never touched."""

    def setUp(self):
        super().setUp()
        self._old_env = {k: os.environ.get(k) for k in ("NUSM_HOME", "NUSM_EVIDENCE_MAX", "NUSM_AGENT", "NUSM_DOCTOR_RUNTIME", "NUSM_OPERATOR")}
        self.home = Path(tempfile.mkdtemp(prefix="nusm-test-"))
        os.environ["NUSM_HOME"] = str(self.home)
        os.environ.pop("NUSM_EVIDENCE_MAX", None)
        os.environ.pop("NUSM_AGENT", None)
        os.environ["NUSM_DOCTOR_RUNTIME"] = "0"  # doctor must not query the real runtime from tests

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.home, ignore_errors=True)
        super().tearDown()
