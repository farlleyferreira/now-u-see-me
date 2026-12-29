"""TEMPORARY CI probe: why does test_ensure_does_not_reuse_insecure_state fail on POSIX? Remove after use."""
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, "src")
os.environ["NUSM_HOME"] = tempfile.mkdtemp()
from nowuseeme import board  # noqa: E402

sf = board.state_file("default")
sf.write_text('{"port":1,"token":"t","pid":1}', encoding="utf-8")
print("PROBE sf:", sf, "exists:", sf.exists(), "secure:", board._state_file_secure(sf))
with mock.patch.object(board, "_state_file_secure", return_value=False), \
        mock.patch.object(board, "_alive", return_value=True), \
        mock.patch.object(board.subprocess, "Popen", side_effect=RuntimeError("no spawn")):
    try:
        board.ensure(operator_id="default", timeout=1.0)
        print("PROBE ensure returned")
    except Exception as e:  # noqa: BLE001
        print("PROBE exception:", type(e).__name__, e)
print("PROBE exists after:", sf.exists(), "mode:", oct(sf.stat().st_mode & 0o777) if sf.exists() else None)
if sf.exists():
    print("PROBE content:", sf.read_text(encoding="utf-8")[:200])
