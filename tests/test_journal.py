import json
import os
import unittest

from nowuseeme import journal, paths
from nowuseeme.store import Store
from tests.support import TempHome


def msg_op(text, demand="d1"):
    return [{"op": "insert", "table": "messages",
             "row": {"demand_id": demand, "author": "product-agent", "kind": "message", "text": text, "created_at": 1.0}}]


class JournalTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def count(self, table="messages"):
        return self.store.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_record_is_atomic(self):
        p = journal.record("message", msg_op("hi"))
        self.assertTrue(p.exists())
        self.assertFalse(list(paths.journal_dir().glob("*.tmp")))
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(data["kind"], "message")
        self.assertIn("sha256", data)

    def test_replay_applies_once(self):
        journal.record("message", msg_op("hi"), key="k1")
        r1 = journal.replay(self.store)
        journal.record("message", msg_op("hi"), key="k1")  # duplicate key (e.g. retried write)
        r2 = journal.replay(self.store)
        self.assertEqual((r1.applied, r2.applied, r2.skipped), (1, 0, 1))
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.count("applied"), 1)
        self.assertFalse(list(paths.journal_dir().glob("*.json")))

    def test_crash_before_apply(self):
        journal.record("message", msg_op("survives a crash"))
        self.store.close()
        self.store = Store(paths.db_path())
        self.assertEqual(journal.replay(self.store).applied, 1)
        self.assertEqual(self.count(), 1)

    def test_bad_sha_quarantined(self):
        p = journal.record("message", msg_op("hi"))
        data = json.loads(p.read_text(encoding="utf-8"))
        data["ops"][0]["row"]["text"] = "tampered"
        p.write_text(json.dumps(data), encoding="utf-8")
        r = journal.replay(self.store)
        self.assertEqual(len(r.quarantined), 1)
        self.assertEqual(self.count(), 0)
        self.assertTrue(list(paths.quarantine_dir().glob("*.json")))

    def test_bad_json_quarantined(self):
        paths.journal_dir().mkdir(parents=True, exist_ok=True)
        (paths.journal_dir() / "0000000000000000001-000001-message.json").write_text("{not json", encoding="utf-8")
        r = journal.replay(self.store)
        self.assertEqual(len(r.quarantined), 1)

    def test_tmp_files_ignored(self):
        paths.journal_dir().mkdir(parents=True, exist_ok=True)
        (paths.journal_dir() / "half-written.json.tmp").write_text("{", encoding="utf-8")
        r = journal.replay(self.store)
        self.assertEqual((r.applied, len(r.quarantined)), (0, 0))

    def test_secret_masked_in_journal_and_db(self):
        p = journal.record("message", msg_op("token sk-ant-api03-abcdefghijklmnopqrstuvwxyz"))
        self.assertNotIn("abcdefghijklmnop", p.read_text(encoding="utf-8"))
        journal.replay(self.store)
        text = self.store.conn.execute("SELECT text FROM messages").fetchone()[0]
        self.assertIn("***", text)

    def test_order_preserved(self):
        for t in ("one", "two", "three"):
            journal.record("message", msg_op(t))
        journal.replay(self.store)
        rows = [r[0] for r in self.store.conn.execute("SELECT text FROM messages ORDER BY id")]
        self.assertEqual(rows, ["one", "two", "three"])

    def test_commit_returns_rowid(self):
        res = journal.commit(self.store, "message", msg_op("hi"))
        self.assertEqual(res["rowids"], [1])

    def test_failed_apply_is_quarantined_not_lost(self):
        bad = [{"op": "insert", "table": "demands",
                "row": {"id": "d", "project_id": "p", "title": "t", "phase": "x", "status": "bogus", "created_at": 0}}]
        journal.record("demand", bad)
        r = journal.replay(self.store)
        self.assertEqual(len(r.quarantined), 1)

    def test_unknown_table_refused(self):
        journal.record("x", [{"op": "insert", "table": "sqlite_master", "row": {"a": 1}}])
        self.assertEqual(len(journal.replay(self.store).quarantined), 1)


if __name__ == "__main__":
    unittest.main()
