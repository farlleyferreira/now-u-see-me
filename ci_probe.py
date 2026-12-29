"""TEMPORARY CI probe: platform diagnostics for POSIX/Windows job failures. Remove after use."""
import getpass
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, "src")
os.environ["NUSM_HOME"] = tempfile.mkdtemp()
from nowuseeme import board  # noqa: E402

if os.name == "nt":
    print("PROBE nt USERNAME:", repr(os.environ.get("USERNAME")), "getuser:", repr(getpass.getuser()))
    d = Path(tempfile.mkdtemp()) / "state-sec"
    d.mkdir()
    print("PROBE dir:", d)
    try:
        board._restrict_windows_acl(d, directory=True)
        print("PROBE restrict ok")
    except Exception as e:  # noqa: BLE001
        print("PROBE restrict raised:", type(e).__name__, e)
    r = board._icacls([str(d)])
    print("PROBE icacls rc:", r.returncode)
    print("PROBE icacls out:", r.stdout.decode("mbcs", errors="replace")[:1500])
    print("PROBE icacls err:", r.stderr.decode("mbcs", errors="replace")[:500])
    print("PROBE restricted?:", board._windows_acl_restricted(d))
else:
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
    print("PROBE exists after:", sf.exists())
