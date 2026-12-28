"""AD-14: independent SQLite writers and a real, offline child process."""
import hashlib
import json
import secrets
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from nowuseeme import auto_session as sessions, board, paths
from nowuseeme.store import Store
from tests.support import TempHome
from tests.test_auto_session import _demand_at_gate, _make_svc


class ModeBTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store, self.svc = _make_svc(self.home)
        self.addCleanup(self.store.close)
        self.pid = self.svc.register_project('test', str(self.home))
        self.did = self.svc.open_demand(self.pid, 'test', 'operator')

    def wait_status(self, expected):
        for _ in range(300):
            row = self.store.conn.execute('SELECT status FROM auto_sessions').fetchone()
            if row and row[0] == expected:
                return
            time.sleep(.02)
        self.fail('session did not reach ' + expected)

    def race(self, other, limit):
        start = threading.Barrier(2)
        finish = threading.Event()
        calls = []

        def run(did, agent, task):
            calls.append(did)
            return finish.wait(5)

        def trigger(did):
            store = Store(paths.db_path())
            try:
                start.wait(5)
                return sessions.auto_dispatch_after_decision(store, did, 'prd', 'approved', limit, run)
            finally:
                store.close()

        try:
            with ThreadPoolExecutor(2) as pool:
                result = list(pool.map(trigger, [self.did, other]))
            self.assertEqual(sum(x is not None for x in result), 1)
        finally:
            finish.set()
        self.wait_status('done')
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.store.conn.execute('SELECT count(*) FROM auto_sessions').fetchone()[0], 1)

    def test_same_demand(self):
        self.race(self.did, 2)

    def test_last_slot(self):
        self.race(self.svc.open_demand(self.pid, 'other', 'operator'), 1)

    def test_board_runner_child(self):
        _demand_at_gate(self.svc, self.store, self.did, 'summary_review')
        secret = secrets.token_urlsafe()
        # Only a digest is embedded in the probe. Exit status is the sole receipt.
        probe = self.home / 'probe.py'
        probe.write_text('import os, sys, hashlib, sqlite3\n'
                         'from pathlib import Path\n'
                         'secret = sys.stdin.read()\n'
                         f'assert hashlib.sha256(secret.encode()).hexdigest() == {hashlib.sha256(secret.encode()).hexdigest()!r}\n'
                         'assert all(secret not in x for x in [*sys.argv, *os.environ.values()])\n'
                         f'assert os.environ["NUSM_DEMAND"] == {self.did!r}\n'
                         'assert os.environ["NUSM_AGENT"] == "product-agent"\n'
                         'assert sys.argv[sys.argv.index("-p")+1] == "nusm-product"\n'
                         f'db = sqlite3.connect({str(paths.db_path())!r})\n'
                         'assert db.execute("SELECT status FROM auto_sessions WHERE id=? AND demand_id=? AND agent=?", '
                         '(os.environ["NUSM_AUTO_SESSION_ID"], os.environ["NUSM_DEMAND"], os.environ["NUSM_AGENT"])).fetchone() == ("running",)\n'
                         'assert not any(secret in x for x in db.iterdump())\n'
                         'assert secret not in Path(sys.argv[sys.argv.index("--query-file")+1]).read_text(encoding="utf-8")\n')
        srv, port, board_token = board.make_server(port=board.free_port(), token='test-browser-token')
        board_thread = threading.Thread(target=srv.serve_forever, daemon=True)
        board_thread.start()
        try:
            with patch('nowuseeme.adapters.hermes.HEADLESS_COMMAND', (sys.executable, str(probe))), patch.object(sessions, '_new_secret', return_value=secret):
                base = f'http://127.0.0.1:{port}'
                request = urllib.request.Request(
                    base + '/api/decide',
                    data=json.dumps({'demand_id': self.did, 'gate': 'summary', 'verdict': 'approved'}).encode(),
                    headers={'X-NUSM-Token': board_token, 'Content-Type': 'application/json', 'Origin': base},
                    method='POST',
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                self.wait_status('done')
        finally:
            srv.shutdown()
            srv.server_close()

    def test_worker_initialization_failure_releases_slot(self):
        sid = sessions.reserve(self.store, self.did, 'architect-agent', max_concurrent=1)
        with patch('nowuseeme.auto_session.Store', side_effect=RuntimeError):
            self.assertFalse(sessions.dispatch(self.store, sid, self.did, 'architect-agent', 'task',
                                               runner=lambda *a: True))
        self.wait_status('failed')
        self.assertTrue(sessions.reserve(self.store, self.did, 'architect-agent', max_concurrent=1))

    def test_start_failure_releases_slot(self):
        with patch('threading.Thread.start', side_effect=RuntimeError):
            self.assertIsNone(sessions.auto_dispatch_after_decision(self.store, self.did, 'prd', 'approved'))
        self.wait_status('failed')
        self.assertTrue(sessions.reserve(self.store, self.did, 'architect-agent', max_concurrent=1))
