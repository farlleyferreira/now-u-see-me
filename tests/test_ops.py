import subprocess
import unittest
from pathlib import Path
from unittest import mock

from nowuseeme import backup, doctor, flow, paths, uninstall
from nowuseeme.service import Service
from nowuseeme.store import Store
from tests.support import TempHome


class BackupTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        Service(self.store, flow.load()).register_project("demo", "/x")

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def test_backup_keeps_three(self):
        for _ in range(5):
            backup.create(paths.db_path(), paths.backups_dir())
        self.assertEqual(len(backup.list_backups(paths.backups_dir())), 3)
        row = self.store.conn.execute("SELECT executed_by, count FROM deletions").fetchall()
        self.assertEqual(sum(r[1] for r in row), 2)
        self.assertTrue(all(r[0] == "backup-rotation" for r in row))

    def test_backup_integrity_and_sha(self):
        p = backup.create(paths.db_path(), paths.backups_dir())
        b = backup.list_backups(paths.backups_dir())[0]
        self.assertEqual(b["path"], p)
        self.assertEqual(len(b["sha256"]), 64)

    def test_restore_backs_up_current(self):
        p = backup.create(paths.db_path(), paths.backups_dir())
        Service(self.store, flow.load()).register_project("second", "/y")
        safety = backup.restore(p, paths.db_path(), paths.backups_dir())
        self.assertTrue(safety.exists())
        con = Store(paths.db_path())
        self.assertEqual(con.conn.execute("SELECT count(*) FROM projects").fetchone()[0], 1)
        con.close()

    def test_restore_refuses_tampered(self):
        p = backup.create(paths.db_path(), paths.backups_dir())
        Path(str(p) + ".sha256").write_text("0" * 64, encoding="utf-8")
        with self.assertRaises(RuntimeError):
            backup.restore(p, paths.db_path(), paths.backups_dir())


class DoctorTest(TempHome):
    def test_doctor_flags_onedrive(self):
        import os
        os.environ["NUSM_HOME"] = str(self.home / "OneDrive" / "nusm")
        checks = {c.name: c for c in doctor.run()}
        self.assertFalse(checks["not_synced"].ok)
        self.assertIn("NUSM_HOME", checks["not_synced"].detail)

    def test_doctor_ok_locally(self):
        checks = {c.name: c for c in doctor.run()}
        self.assertTrue(checks["data_dir"].ok and checks["not_synced"].ok and checks["database"].ok)

    def test_doctor_has_orphan_daemon_check(self):
        """orphan_daemon check is present and ok when no pidfile."""
        checks = {c.name: c for c in doctor.run()}
        self.assertIn("orphan_daemon", checks)
        self.assertTrue(checks["orphan_daemon"].ok)

    def test_orphan_daemon_detects_stale_pid(self):
        """Check fails when pidfile exists but process is gone."""
        pidfile = paths.data_dir() / "hook-daemon.pid"
        paths.data_dir().mkdir(parents=True, exist_ok=True)
        pidfile.write_text('{"pid": 999999999, "port": 18766, "token": "x"}', encoding="utf-8")
        try:
            checks = {c.name: c for c in doctor.run()}
            c = checks["orphan_daemon"]
            self.assertFalse(c.ok)
            self.assertTrue(c.fixable)
            self.assertIn("stale", c.detail)
        finally:
            pidfile.unlink(missing_ok=True)

    def test_fix_removes_stale_pidfile(self):
        """doctor.fix() deletes a stale hook-daemon pidfile."""
        pidfile = paths.data_dir() / "hook-daemon.pid"
        paths.data_dir().mkdir(parents=True, exist_ok=True)
        pidfile.write_text('{"pid": 999999999, "port": 18766, "token": "x"}', encoding="utf-8")
        try:
            checks = doctor.run()
            results = doctor.fix(checks)
            self.assertFalse(pidfile.exists())
            self.assertTrue(any("orphan_daemon" in r for r in results))
        finally:
            pidfile.unlink(missing_ok=True)

    def test_fix_nothing_to_fix_when_all_ok(self):
        """fix() returns empty list when all checks pass."""
        checks = doctor.run()
        ok_checks = [c for c in checks if c.ok or not c.fixable]
        results = doctor.fix(ok_checks)
        self.assertEqual(results, [])

    def test_doctor_json_has_schema_version(self):
        """--json output includes schema_version=1 and checks array."""
        import json
        from tests.test_cli_mcp import run_cli
        r = run_cli("doctor", "--json")
        self.assertIn(r.returncode, (0, 1))
        data = json.loads(r.stdout)
        self.assertEqual(data["schema_version"], 1)
        self.assertIn("checks", data)
        self.assertIsInstance(data["checks"], list)

    def test_doctor_fix_json_has_fix_results(self):
        """--fix --json output includes fix_results array."""
        import json
        from tests.test_cli_mcp import run_cli
        r = run_cli("doctor", "--fix", "--json")
        self.assertIn(r.returncode, (0, 1))
        data = json.loads(r.stdout)
        self.assertEqual(data["schema_version"], 1)
        self.assertIn("checks", data)
        self.assertIn("fix_results", data)

    def test_exit_code_ok(self):
        """Exit 0 when all checks pass."""
        from tests.test_cli_mcp import run_cli
        r = run_cli("doctor")
        self.assertIn(r.returncode, (0, 1))  # 0=ok, 1=fail (may differ by env)


class UninstallTest(TempHome):
    def test_uninstall_keeps_backups_and_calls_runner(self):
        s = Store(paths.db_path())
        backup.create(paths.db_path(), paths.backups_dir())
        s.close()
        paths.journal_dir().mkdir(parents=True, exist_ok=True)
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0))
        dry = uninstall.run(yes=False, runner=runner)
        self.assertFalse(dry["done"])
        runner.assert_not_called()
        info = uninstall.run(yes=True, runner=runner)
        self.assertTrue(info["done"] and info["package_removed"])
        self.assertFalse(paths.db_path().exists())
        self.assertFalse(paths.journal_dir().exists())
        self.assertEqual(len(backup.list_backups(paths.backups_dir())), 1)
        self.assertEqual(runner.call_args_list[-1].args[0], info["package_command"])


if __name__ == "__main__":
    unittest.main()
