import json
import sqlite3
from contextlib import redirect_stdout
from io import StringIO

from nowuseeme import cli, notify, paths
from nowuseeme.store import Store
from tests.support import TempHome


class NotifyTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = Store(paths.db_path())
        self.addCleanup(self.store.close)
        self.store.conn.execute("INSERT INTO demands(id,project_id,title,phase,status,created_at) VALUES('d','p','D','execution','open',0)")

    def run_cli(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(cli.main([*args, '--json']), 0)
        return json.loads(output.getvalue())

    def test_strict_sla_batches_and_durable_ack(self):
        self.store.conn.executemany("INSERT INTO messages(demand_id,author,kind,text,created_at) VALUES('d','agent','message','@operator',?)", [(0,)] * 7)
        self.assertEqual(notify.run_watchdog(self.store, _now=28800), [])
        batches = notify.run_watchdog(self.store, _now=28801)
        self.assertEqual([b['count'] for b in batches], [3, 3, 1])
        receipts = self.run_cli('notify-list', '--demand', 'd')['notifications']
        self.assertEqual(len(receipts), 7)
        nid = receipts[0]['id']
        self.assertTrue((self.home / 'outbox' / (nid + '.json')).is_file())
        self.run_cli('notify-ack', nid)
        stamp = next(r['acknowledged_at'] for r in self.run_cli('notify-list')['notifications'] if r['id'] == nid)
        self.assertIsNotNone(stamp)
        self.run_cli('notify-ack', nid)
        self.assertEqual(stamp, self.store.conn.execute('SELECT acknowledged_at FROM notifications WHERE id=?', (nid,)).fetchone()[0])
        self.assertEqual(len(self.run_cli('notify-list', '--unacked-only')['notifications']), 6)
        self.assertEqual(self.run_cli('notify')['batches'], [])

    def mention(self):
        self.store.conn.execute("INSERT INTO messages(demand_id,author,kind,text,created_at) VALUES('d','agent','message','@operator',0)")

    def test_concurrent_delivery_after_scan(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from unittest.mock import patch

        self.mention()
        barrier = Barrier(2)
        send = notify.send_notification

        def simultaneous(*args, **kwargs):
            barrier.wait(timeout=5)
            return send(*args, **kwargs)

        def run(_):
            store = Store(paths.db_path())
            try:
                return notify.run_watchdog(store, _now=28801)
            finally:
                store.close()

        with patch.object(notify, 'send_notification', simultaneous), ThreadPoolExecutor(2) as pool:
            batches = list(pool.map(run, range(2)))
        self.assertEqual(sorted(map(len, batches)), [0, 1])
        self.assertEqual(len(notify.list_notifications(self.store)), 1)
        self.assertEqual(len(list((self.home / 'outbox').glob('*.json'))), 1)

    def test_failed_outbox_is_retryable(self):
        self.mention()
        outbox = self.home / 'outbox'
        outbox.touch()
        with self.assertRaises(OSError):
            notify.run_watchdog(self.store, _now=28801)
        self.assertEqual(notify.list_notifications(self.store), [])
        outbox.unlink()
        self.assertEqual(notify.run_watchdog(self.store, _now=28802)[0]['count'], 1)

    def test_reentry_reblock_and_document_revision_restart_sla(self):
        db = self.store.conn
        db.execute("UPDATE demands SET phase='prd_review' WHERE id='d'")
        doc = "INSERT INTO documents(demand_id,kind,version,content,sha256,author,created_at) VALUES('d','prd',?,'x','x','agent',?)"
        db.execute(doc, (1, 0))
        db.execute("INSERT INTO cards(id,demand_id,level,title,column_name,blocked,created_at) VALUES('c','d','task','C','dev',1,0)")
        transition = "INSERT INTO transitions(demand_id,card_id,to_state,actor,created_at) VALUES('d',?,?,'agent',?)"
        for ts in (0, 30000):
            db.executemany(transition, [(None, 'prd_review', ts), ('c', 'blocked', ts)])
            self.assertEqual(notify.scan_pending(self.store, ts + 28800), [])
            self.assertEqual(notify.run_watchdog(self.store, _now=ts + 28801)[0]['count'], 2)
        db.execute(doc, (2, 60000))
        self.assertEqual(notify.run_watchdog(self.store, _now=88800), [])
        self.assertEqual(notify.run_watchdog(self.store, _now=88801)[0]['count'], 1)

    def test_v11_upgrade_retains_data_and_backup(self):
        self.store.conn.execute('DROP TABLE notifications')
        self.store.conn.execute("UPDATE meta SET value='11' WHERE key='schema_version'")
        self.store.migrate(self.home / 'backups')
        self.assertEqual(self.store.schema_version(), 13)
        self.assertEqual(notify.list_notifications(self.store), [])
        self.assertEqual(self.store.conn.execute('SELECT id FROM demands').fetchone()[0], 'd')
        backup, = (self.home / 'backups').glob('*.db')
        con = sqlite3.connect(backup)
        try:
            self.assertEqual(con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], '11')
            self.assertFalse(con.execute("SELECT 1 FROM sqlite_master WHERE name='notifications'").fetchone())
        finally:
            con.close()
