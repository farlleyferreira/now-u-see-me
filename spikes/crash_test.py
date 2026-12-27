"""Simulated-crash test for the v0.1 exit criterion: zero state loss.

Scenarios tested:
1. Journal entry written, process "crashes" (service closed) before SQLite commit
   → data fully recovered when the service is reopened (replay on startup).
2. Partial .tmp file left by a crash mid-write → ignored, no corruption.
3. Multiple sequential journal entries: entries before the simulated crash are
   all applied; pending entries are replayed on restart.
4. Idempotency: a replayed entry is applied exactly once even if the same key
   arrives twice (simulates a double-replay after a crash).
5. Corrupted journal entry (sha256 mismatch) → quarantined, rest of data intact.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from nowuseeme import journal, paths
from nowuseeme.app import open_service
from nowuseeme.store import Store, new_id, now


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fresh_home():
    """Return a temporary directory and set NUSM_HOME to it."""
    d = tempfile.mkdtemp(prefix="nusm-crash-")
    os.environ["NUSM_HOME"] = d
    return d


def _teardown(home):
    shutil.rmtree(home, ignore_errors=True)


def _project_ops(project_id, name="crash-test"):
    return [{"op": "insert", "table": "projects",
             "row": {"id": project_id, "name": name, "root": "/tmp/crash", "created_at": now()}}]


def _demand_ops(project_id, demand_id, title="Crash test demand"):
    t = now()
    return [
        {"op": "insert", "table": "demands",
         "row": {"id": demand_id, "project_id": project_id, "title": title,
                 "phase": "interview", "status": "open", "branch": f"nusm/{demand_id}",
                 "risk_flags": "[]", "created_at": t}},
        {"op": "insert", "table": "transitions",
         "row": {"demand_id": demand_id, "from_state": None, "to_state": "interview",
                 "actor": "product-agent", "created_at": t}},
    ]


# ---------------------------------------------------------------------------
# Test cases
# ---------------------------------------------------------------------------

class CrashRecoveryTest(unittest.TestCase):
    """Each test gets a fresh NUSM_HOME to avoid interference."""

    def setUp(self):
        self._old_home = os.environ.get("NUSM_HOME")
        self.home = _fresh_home()

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("NUSM_HOME", None)
        else:
            os.environ["NUSM_HOME"] = self._old_home
        _teardown(self.home)

    # ------------------------------------------------------------------
    # Scenario 1: journal entry on disk, never applied → recovered
    # ------------------------------------------------------------------
    def test_crash_after_journal_write_before_apply(self):
        """
        Simulates a crash between journal.record() and apply():
        the entry is on disk but SQLite was never updated.
        On restart (open_service → replay), the entry must be applied.
        """
        # Step 1: open store, write journal entries manually (don't apply them)
        store = Store(paths.db_path())
        pid, did = new_id("prj"), new_id("dem")
        journal.record("project", _project_ops(pid), key="crash-scenario-1-prj")
        journal.record("demand", _demand_ops(pid, did), key="crash-scenario-1-dem")
        store.close()  # simulate crash (store closed without applying the entries)

        # Step 2: restart – open_service calls replay() automatically
        svc = open_service()
        try:
            row = svc.store.conn.execute("SELECT title FROM demands WHERE id=?", (did,)).fetchone()
            self.assertIsNotNone(row, "demand must be recovered after crash")
            self.assertEqual(row[0], "Crash test demand")
            # journal entries should have been consumed
            self.assertFalse(list(paths.journal_dir().glob("*.json")),
                             "journal files must be cleaned up after successful replay")
            # applied table must have both keys
            for key in ("crash-scenario-1-prj", "crash-scenario-1-dem"):
                applied = svc.store.conn.execute("SELECT key FROM applied WHERE key=?", (key,)).fetchone()
                self.assertIsNotNone(applied, f"key {key!r} must be in applied table")
        finally:
            svc.store.close()

    # ------------------------------------------------------------------
    # Scenario 2: .tmp file left by crash mid-write → ignored
    # ------------------------------------------------------------------
    def test_crash_mid_journal_write_tmp_ignored(self):
        """
        If the process crashes while writing the journal entry (before os.replace),
        a .tmp file is left.  On restart it must be silently ignored.
        """
        store = Store(paths.db_path())
        store.close()

        # Simulate: half-written .tmp
        jdir = paths.journal_dir()
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "0000000000000000001-0000001-000001-demand.json.tmp").write_text(
            "{incomplete", encoding="utf-8")

        svc = open_service()
        try:
            # tmp file must still be there (ignored, not quarantined)
            self.assertTrue(list(jdir.glob("*.tmp")),
                            ".tmp file should still be present")
            # no quarantine entries
            self.assertFalse(list(paths.quarantine_dir().glob("*.json")),
                             "tmp file must not be quarantined")
            # DB is clean
            count = svc.store.conn.execute("SELECT count(*) FROM demands").fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            svc.store.close()

    # ------------------------------------------------------------------
    # Scenario 3: multiple entries – all applied after crash
    # ------------------------------------------------------------------
    def test_multiple_entries_all_recovered(self):
        """
        Several journal entries written in sequence; crash before any apply.
        All must be recovered in order.
        """
        store = Store(paths.db_path())
        t0 = now()
        pid = new_id("prj")
        journal.record("project", [
            {"op": "insert", "table": "projects",
             "row": {"id": pid, "name": "multi", "root": "/tmp/m", "created_at": t0}}
        ], key="multi-prj")
        # three demands
        dids = []
        for i in range(3):
            did = new_id("dem")
            dids.append(did)
            journal.record("demand", [
                {"op": "insert", "table": "demands",
                 "row": {"id": did, "project_id": pid, "title": f"demand {i}",
                         "phase": "interview", "status": "open", "branch": f"nusm/{did}",
                         "risk_flags": "[]", "created_at": now()}}
            ], key=f"multi-dem-{i}")
        store.close()  # crash

        svc = open_service()
        try:
            count = svc.store.conn.execute("SELECT count(*) FROM demands").fetchone()[0]
            self.assertEqual(count, 3, "all 3 demands must be recovered")
            titles = [r[0] for r in svc.store.conn.execute("SELECT title FROM demands ORDER BY title")]
            self.assertEqual(titles, ["demand 0", "demand 1", "demand 2"])
        finally:
            svc.store.close()

    # ------------------------------------------------------------------
    # Scenario 4: idempotency – same key replayed twice → applied once
    # ------------------------------------------------------------------
    def test_idempotent_replay_after_crash(self):
        """
        If the process crashes after apply() but before os.unlink() of the journal
        entry, replay() will see the same key again and skip it without corruption.
        """
        store = Store(paths.db_path())
        pid, did = new_id("prj"), new_id("dem")
        key_prj = "idempotent-crash-prj"
        key_dem = "idempotent-crash-dem"

        # First apply (normal path)
        journal.commit(store, "project", _project_ops(pid), key=key_prj)
        journal.commit(store, "demand", _demand_ops(pid, did), key=key_dem)
        # Simulate: file somehow not removed (crash after apply, before unlink)
        journal.record("project", _project_ops(pid), key=key_prj)   # same key, same ops
        journal.record("demand", _demand_ops(pid, did), key=key_dem)  # same key, same ops

        store.close()  # crash

        svc = open_service()
        try:
            # Must have exactly 1 demand, not 2
            count = svc.store.conn.execute("SELECT count(*) FROM demands").fetchone()[0]
            self.assertEqual(count, 1, "idempotency: demand must exist exactly once")
            # applied table still has the keys
            for key in (key_prj, key_dem):
                applied = svc.store.conn.execute("SELECT key FROM applied WHERE key=?", (key,)).fetchone()
                self.assertIsNotNone(applied, f"key {key!r} must be in applied table")
        finally:
            svc.store.close()

    # ------------------------------------------------------------------
    # Scenario 5: corrupted entry quarantined, good data intact
    # ------------------------------------------------------------------
    def test_corrupted_entry_quarantined_data_intact(self):
        """
        A good entry and a corrupted entry in the journal.
        The corrupted entry is quarantined; the good entry is applied.
        """
        store = Store(paths.db_path())
        pid1, did1 = new_id("prj"), new_id("dem")
        pid2, did2 = new_id("prj"), new_id("dem")

        # Good entries (project + demand)
        journal.record("project", _project_ops(pid1, "good"), key="good-prj")
        journal.record("demand", _demand_ops(pid1, did1, "Good demand"), key="good-dem")
        # Second project entry (good)
        journal.record("project", _project_ops(pid2, "bad"), key="bad-prj")
        # Corrupted demand entry (tamper sha256)
        p = journal.record("demand", _demand_ops(pid2, did2, "Bad demand"), key="bad-dem")
        data = json.loads(p.read_text(encoding="utf-8"))
        data["ops"][0]["row"]["title"] = "tampered after signing"
        p.write_text(json.dumps(data), encoding="utf-8")

        store.close()  # crash

        svc = open_service()
        try:
            # Good demand is present
            self.assertIsNotNone(
                svc.store.conn.execute("SELECT 1 FROM demands WHERE id=?", (did1,)).fetchone(),
                "good entry must be recovered")
            # Bad demand is NOT present
            self.assertIsNone(
                svc.store.conn.execute("SELECT 1 FROM demands WHERE id=?", (did2,)).fetchone(),
                "tampered entry must NOT be applied")
            # Bad entry is in quarantine
            self.assertTrue(list(paths.quarantine_dir().glob("*.json")),
                            "corrupted entry must be quarantined")
        finally:
            svc.store.close()


# ---------------------------------------------------------------------------
# End-to-end service-level crash test
# ---------------------------------------------------------------------------

class ServiceCrashTest(unittest.TestCase):
    """Uses open_service (full stack) to verify that a crash during a real
    service call leaves no state loss."""

    def setUp(self):
        self._old_home = os.environ.get("NUSM_HOME")
        self.home = _fresh_home()

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("NUSM_HOME", None)
        else:
            os.environ["NUSM_HOME"] = self._old_home
        _teardown(self.home)

    def test_full_demand_lifecycle_survives_crash_between_calls(self):
        """
        Open a demand, post a message, 'crash' (close the service without
        draining any pending journal), then restart.  All data must be there.
        """
        svc = open_service()
        pid = svc.register_project("e2e-crash", "/tmp/e2e")
        did = svc.open_demand(pid, "Crash survival demand", "product-agent")
        svc.set_track(did, "lean", "product-agent", "small change", set())
        mid = svc.post(did, "product-agent", "Interview: what should the button say?")
        svc.store.close()  # simulate crash

        # Restart
        svc2 = open_service()
        try:
            row = svc2.store.conn.execute("SELECT track, phase FROM demands WHERE id=?", (did,)).fetchone()
            self.assertIsNotNone(row, "demand must exist after restart")
            self.assertEqual(row["track"], "lean")
            self.assertEqual(row["phase"], "interview")
            msgs = svc2.store.conn.execute(
                "SELECT author, text FROM messages WHERE demand_id=? AND kind='message'", (did,)).fetchall()
            self.assertEqual(len(msgs), 1)
            self.assertIn("Interview", msgs[0]["text"])
        finally:
            svc2.store.close()


if __name__ == "__main__":
    import sys
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(CrashRecoveryTest))
    suite.addTests(loader.loadTestsFromTestCase(ServiceCrashTest))
    runner = unittest.TextTestRunner(verbosity=2, stream=sys.stdout)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
