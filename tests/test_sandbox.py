"""Tests for sandbox.py and service.register_project sandbox_required refusal."""
from __future__ import annotations

import os
import sys
import shutil
import unittest
from pathlib import Path
from unittest import mock

from tests.support import TempHome


class SandboxContextManagerTest(unittest.TestCase):
    """sandbox.SandboxHome creates a fresh NUSM_HOME and removes it on exit."""

    def _prev_home(self):
        return os.environ.get("NUSM_HOME")

    def test_sandbox_creates_directory(self):
        from nowuseeme.sandbox import SandboxHome

        outer = os.environ.get("NUSM_HOME")
        with SandboxHome() as p:
            self.assertTrue(p.exists(), "sandbox dir must exist inside the with block")
            self.assertTrue(p.name.startswith("nusm-test-"), "prefix must be nusm-test-")
            self.assertEqual(os.environ.get("NUSM_HOME"), str(p))
        # after exit: dir gone, env restored
        self.assertFalse(p.exists(), "sandbox dir must be deleted after exit")
        self.assertEqual(os.environ.get("NUSM_HOME"), outer)

    def test_sandbox_deleted_on_exception(self):
        from nowuseeme.sandbox import SandboxHome

        captured_path = None
        try:
            with SandboxHome() as p:
                captured_path = p
                raise RuntimeError("intentional test error")
        except RuntimeError:
            pass
        self.assertIsNotNone(captured_path)
        self.assertFalse(captured_path.exists(), "sandbox dir must be deleted even on exception")

    def test_sandbox_restores_nusm_home_after_exception(self):
        from nowuseeme.sandbox import SandboxHome

        outer = os.environ.get("NUSM_HOME")
        try:
            with SandboxHome():
                raise ValueError("boom")
        except ValueError:
            pass
        self.assertEqual(os.environ.get("NUSM_HOME"), outer)

    def test_sandbox_home_contextmanager_alias(self):
        from nowuseeme.sandbox import sandbox_home

        with sandbox_home() as p:
            self.assertTrue(p.exists())
        self.assertFalse(p.exists())

    def test_sandbox_does_not_leak_to_real_data_dir(self):
        """NUSM_HOME inside sandbox must differ from the real default data dir."""
        from nowuseeme.sandbox import SandboxHome
        from nowuseeme import paths

        # save and clear NUSM_HOME so paths.data_dir() returns the real default
        saved = os.environ.pop("NUSM_HOME", None)
        try:
            real_dir = paths.data_dir()
            with SandboxHome() as p:
                self.assertNotEqual(p, real_dir)
        finally:
            if saved is not None:
                os.environ["NUSM_HOME"] = saved


class SandboxRefusalTest(TempHome):
    """service.register_project allows nusm-test-* roots only when NUSM_HOME is set."""

    def _open_service(self):
        from nowuseeme.app import open_service
        return open_service()

    def test_allowed_under_nusm_home(self):
        """When NUSM_HOME is set (TempHome sets it), nusm-test-* root is allowed."""
        # TempHome has already set NUSM_HOME to a nusm-test-* dir, so we can register one
        svc = self._open_service()
        # The root we try to register is a nusm-test-* path, but NUSM_HOME is set → allowed
        fake_root = str(self.home / "nusm-test-some-project")
        pid = svc.register_project("test-proj", fake_root)
        self.assertTrue(pid.startswith("prj_"))

    def test_refused_on_real_dir(self):
        """When NUSM_HOME is absent, nusm-test-* root must be refused with sandbox_required."""
        from nowuseeme.service import Refused

        saved = os.environ.pop("NUSM_HOME", None)
        try:
            # Must NOT touch the real DB, so we build a service with a tmp DB
            # but without NUSM_HOME in env (simulate the guard condition)
            import tempfile
            tmp_dir = Path(tempfile.mkdtemp(prefix="nusm-guard-"))
            try:
                from nowuseeme.store import Store
                from nowuseeme.flow import load as load_flow
                from nowuseeme.service import Service
                store = Store(tmp_dir / "nowuseeme.db", backup_dir=tmp_dir / "backups")
                svc = Service(store, load_flow())
                fake_root = str(tmp_dir / "nusm-test-probe")
                with self.assertRaises(Refused) as ctx:
                    svc.register_project("probe", fake_root)
                self.assertEqual(ctx.exception.code, "sandbox_required")
                self.assertIn("nusm-test-", ctx.exception.reason)
            finally:
                store.close()
                shutil.rmtree(tmp_dir, ignore_errors=True)
        finally:
            if saved is not None:
                os.environ["NUSM_HOME"] = saved

    def test_non_test_root_allowed_without_nusm_home(self):
        """Normal roots must NOT be blocked even when NUSM_HOME is absent."""
        import tempfile

        saved = os.environ.pop("NUSM_HOME", None)
        try:
            tmp_dir = Path(tempfile.mkdtemp(prefix="nusm-guard-"))
            try:
                from nowuseeme.store import Store
                from nowuseeme.flow import load as load_flow
                from nowuseeme.service import Service
                store = Store(tmp_dir / "nowuseeme.db", backup_dir=tmp_dir / "backups")
                svc = Service(store, load_flow())
                normal_root = str(tmp_dir / "my-real-project")
                with mock.patch("nowuseeme.paths.journal_dir", return_value=tmp_dir / "journal"):
                    pid = svc.register_project("real-proj", normal_root)
                self.assertTrue(pid.startswith("prj_"))
            finally:
                store.close()
                shutil.rmtree(tmp_dir, ignore_errors=True)
        finally:
            if saved is not None:
                os.environ["NUSM_HOME"] = saved


class ZzGuardSandboxTest(TempHome):
    """Ensure test_zz_guard keeps passing: nusm-test-* roots do not enter the real DB."""

    def test_zz_guard_still_passes_via_sandbox(self):
        """Sandbox creates a fresh DB; real DB is never touched."""
        from nowuseeme.sandbox import SandboxHome

        outer_home = os.environ.get("NUSM_HOME")  # the TempHome temp dir
        with SandboxHome() as p:
            # inside the sandbox, open a service and register a project
            from nowuseeme.app import open_service
            svc = open_service()
            pid = svc.register_project("sandbox-proj", str(p / "nusm-test-inner"))
            self.assertTrue(pid.startswith("prj_"))
            # close the store so Windows releases the file lock before rmtree
            svc.store.close()
        # after sandbox exits, env is back to TempHome's value
        self.assertEqual(os.environ.get("NUSM_HOME"), outer_home)
        self.assertFalse(p.exists(), "sandbox must be cleaned up")


if __name__ == "__main__":
    unittest.main()
