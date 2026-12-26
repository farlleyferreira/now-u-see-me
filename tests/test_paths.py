import os
import unittest
from pathlib import Path
from unittest import mock

from nowuseeme import paths
from tests.support import TempHome


class PathsTest(TempHome):
    def test_nusm_home_env_wins(self):
        self.assertEqual(paths.data_dir(), self.home)
        self.assertEqual(paths.db_path(), self.home / "nowuseeme.db")
        self.assertEqual(paths.journal_dir(), self.home / "journal")
        self.assertEqual(paths.quarantine_dir(), self.home / "journal" / "quarantine")
        self.assertEqual(paths.backups_dir(), self.home / "backups")

    def test_default_windows_localappdata(self):
        env = {"LOCALAPPDATA": r"C:\Users\x\AppData\Local"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(paths, "_is_windows", return_value=True):
            self.assertEqual(paths.data_dir(), Path(r"C:\Users\x\AppData\Local") / "nowuseeme")

    def test_default_posix_home(self):
        keep = {k: v for k, v in os.environ.items() if k in ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH")}
        with mock.patch.dict(os.environ, keep, clear=True), mock.patch.object(paths, "_is_windows", return_value=False):
            self.assertEqual(paths.data_dir(), Path.home() / ".nowuseeme")

    def test_is_synced_folder(self):
        for p in (r"C:\Users\x\OneDrive\data", "/home/x/Dropbox/a", "/Users/x/Library/Mobile Documents/iCloudDrive/a",
                  r"G:\Google Drive\a", r"C:\Users\x\OneDrive - Contoso\a"):
            self.assertTrue(paths.is_synced_folder(Path(p)), p)
        for p in (r"C:\Users\x\AppData\Local\nowuseeme", "/home/x/.nowuseeme"):
            self.assertFalse(paths.is_synced_folder(Path(p)), p)


if __name__ == "__main__":
    unittest.main()
