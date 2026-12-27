import sqlite3
import unittest

from nowuseeme import paths
from nowuseeme.store import Store, SCHEMA_VERSION, new_id
from tests.support import TempHome


class StoreTest(TempHome):
    def test_creates_schema_v1(self):
        s = Store(paths.db_path())
        self.assertEqual(s.schema_version(), SCHEMA_VERSION)
        tables = {r[0] for r in s.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("meta", "projects", "demands", "messages", "decisions", "documents", "cards", "criteria",
                  "transitions", "evidence", "runs", "claims", "deletions", "applied"):
            self.assertIn(t, tables)

    def test_write_rolls_back_on_error(self):
        s = Store(paths.db_path())
        with self.assertRaises(RuntimeError):
            with s.write() as c:
                c.execute("INSERT INTO projects(id,name,root,created_at) VALUES ('p1','x','/x',0)")
                raise RuntimeError("boom")
        self.assertEqual(s.conn.execute("SELECT count(*) FROM projects").fetchone()[0], 0)

    def test_migrate_backs_up_before_change(self):
        db = paths.db_path()
        db.parent.mkdir(parents=True, exist_ok=True)
        raw = sqlite3.connect(db)
        raw.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        raw.execute("INSERT INTO meta VALUES('schema_version','0')")
        raw.commit()
        raw.close()
        s = Store(db, backup_dir=paths.backups_dir())
        self.assertEqual(s.schema_version(), SCHEMA_VERSION)
        self.assertTrue(any(paths.backups_dir().glob("*pre-migrate*.db")))

    def test_upgrade_v1_database(self):
        db = paths.db_path()
        db.parent.mkdir(parents=True, exist_ok=True)
        raw = sqlite3.connect(db)
        raw.executescript("""
            CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
            INSERT INTO meta VALUES('schema_version','1');
            CREATE TABLE demands(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, title TEXT NOT NULL, track TEXT,
              phase TEXT NOT NULL, status TEXT NOT NULL, branch TEXT, created_at REAL NOT NULL, closed_at REAL);
            CREATE TABLE decisions(id TEXT PRIMARY KEY, demand_id TEXT NOT NULL, gate TEXT NOT NULL, verdict TEXT NOT NULL,
              condition TEXT, actor TEXT NOT NULL, by_proxy INTEGER NOT NULL DEFAULT 0, message_id INTEGER, reason TEXT,
              created_at REAL NOT NULL);
            CREATE TABLE evidence(id TEXT PRIMARY KEY, demand_id TEXT NOT NULL, card_id TEXT, kind TEXT NOT NULL,
              data BLOB NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL, truncated INTEGER NOT NULL DEFAULT 0,
              commit_sha TEXT, created_at REAL NOT NULL);
            CREATE TABLE cards(id TEXT PRIMARY KEY, demand_id TEXT, assignee TEXT);
            INSERT INTO cards VALUES('c','d','developer-agent');
            CREATE TABLE applied(key TEXT PRIMARY KEY, applied_at REAL NOT NULL);
            INSERT INTO demands VALUES('d','p','t',NULL,'interview','open',NULL,0,NULL);
        """)
        raw.close()
        s = Store(db, backup_dir=paths.backups_dir())
        self.assertEqual(s.schema_version(), SCHEMA_VERSION)
        self.assertEqual(tuple(s.conn.execute("SELECT assignee, is_evaluation FROM cards").fetchone()),
                         ("developer-agent", 0))
        self.assertEqual(s.conn.execute("SELECT risk_flags FROM demands").fetchone()[0], "[]")
        s.close()

    def test_integrity_ok(self):
        self.assertTrue(Store(paths.db_path()).integrity_ok())

    def test_check_constraints(self):
        s = Store(paths.db_path())
        with self.assertRaises(sqlite3.IntegrityError):
            with s.write() as c:
                c.execute("INSERT INTO demands(id,project_id,title,phase,status,created_at) "
                          "VALUES('d','p','t','interview','bogus',0)")

    def test_wal_mode(self):
        s = Store(paths.db_path())
        self.assertEqual(s.conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")

    def test_new_id(self):
        a, b = new_id("dem"), new_id("dem")
        self.assertTrue(a.startswith("dem_") and len(a) == 16 and a != b)


if __name__ == "__main__":
    unittest.main()
