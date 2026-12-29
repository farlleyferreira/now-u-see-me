"""SQLite store: the single source of truth."""
from __future__ import annotations

import contextlib
import hashlib
import re
import sqlite3
import time
import uuid
from importlib import resources
from pathlib import Path

SCHEMA_VERSION = 13

# Upgrades applied in order to databases created by older versions (schema.sql always holds the latest shape).
_UPGRADES = {
    2: [
        "ALTER TABLE demands ADD COLUMN risk_flags TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE decisions ADD COLUMN doc_version INTEGER",
        "ALTER TABLE evidence ADD COLUMN author TEXT",
        "ALTER TABLE applied ADD COLUMN result TEXT",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_decisions_message ON decisions(message_id) WHERE message_id IS NOT NULL",
    ],
    3: ["ALTER TABLE cards ADD COLUMN is_evaluation INTEGER NOT NULL DEFAULT 0"],
    4: ["ALTER TABLE cards ADD COLUMN blocked INTEGER NOT NULL DEFAULT 0"],
    5: ["ALTER TABLE demands ADD COLUMN wip_limit INTEGER NOT NULL DEFAULT 3"],
    6: [
        "CREATE TABLE IF NOT EXISTS card_deps("
        "card_id TEXT NOT NULL, depends_on TEXT NOT NULL, PRIMARY KEY(card_id, depends_on))"
    ],
    7: [
        "CREATE TABLE IF NOT EXISTS board_sessions("
        "session_id TEXT PRIMARY KEY, "
        "operator_id TEXT NOT NULL DEFAULT 'default', "
        "port INTEGER UNIQUE NOT NULL, "
        "token TEXT NOT NULL, "
        "pid INTEGER NOT NULL, "
        "started_at REAL NOT NULL)"
    ],
    8: [
        "CREATE TABLE IF NOT EXISTS auto_sessions("
        "id TEXT PRIMARY KEY, "
        "demand_id TEXT NOT NULL, "
        "agent TEXT NOT NULL, "
        "token TEXT NOT NULL, "
        "status TEXT NOT NULL CHECK (status IN ('reserved','running','done','failed')), "
        "triggered_by_gate TEXT, "
        "created_at REAL NOT NULL, "
        "finished_at REAL)"
    ],
    9: [
        "CREATE TABLE IF NOT EXISTS atlas_rules("
        "project_id TEXT NOT NULL, "
        "rule_id TEXT NOT NULL, "
        "text TEXT NOT NULL, "
        "source TEXT NOT NULL DEFAULT '', "
        "demand_id TEXT, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY(project_id, rule_id))",
        "CREATE TABLE IF NOT EXISTS atlas_tech("
        "project_id TEXT NOT NULL, "
        "name TEXT NOT NULL, "
        "kind TEXT NOT NULL, "
        "deps TEXT NOT NULL DEFAULT '[]', "
        "last_seen_sha TEXT, "
        "demand_id TEXT, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY(project_id, name))",
        "CREATE INDEX IF NOT EXISTS ix_atlas_rules_demand ON atlas_rules(demand_id)",
        "CREATE INDEX IF NOT EXISTS ix_atlas_tech_demand ON atlas_tech(demand_id)",
    ],
    10: [
        # M-05: mark demands about the kit repository itself (self-audit cycles)
        "ALTER TABLE demands ADD COLUMN is_kit_cycle INTEGER NOT NULL DEFAULT 0",
        # M-04: persistent snapshot of a cycle when the demand reaches ready_for_merge
        "CREATE TABLE IF NOT EXISTS cycle_snapshots("
        "id TEXT PRIMARY KEY, "
        "demand_id TEXT NOT NULL REFERENCES demands(id), "
        "created_at TEXT NOT NULL, "
        "prd_md TEXT, "
        "trd_md TEXT, "
        "report_html TEXT, "
        "decisions_json TEXT)",
        "CREATE INDEX IF NOT EXISTS ix_cycle_snapshots_demand ON cycle_snapshots(demand_id)",
    ],
    11: [
        "CREATE TABLE IF NOT EXISTS threat_models("
        "id TEXT PRIMARY KEY, "
        "demand_id TEXT NOT NULL, "
        "version INTEGER NOT NULL, "
        "content TEXT NOT NULL, "
        "sha256 TEXT NOT NULL, "
        "author TEXT NOT NULL, "
        "created_at REAL NOT NULL, "
        "UNIQUE(demand_id, version))",
        "CREATE INDEX IF NOT EXISTS ix_threat_models_demand ON threat_models(demand_id)",
        "CREATE TABLE IF NOT EXISTS security_findings("
        "id TEXT PRIMARY KEY, "
        "demand_id TEXT NOT NULL, "
        "card_id TEXT, "
        "kind TEXT NOT NULL CHECK (kind IN ('secret','injection','authz','dependency','other')), "
        "severity TEXT NOT NULL CHECK (severity IN ('critical','high','medium','low')), "
        "status TEXT NOT NULL CHECK (status IN ('open','resolved','false_positive','accepted','redacted')), "
        "location TEXT, "
        "detail TEXT, "
        "acceptance_by TEXT, "
        "acceptance_note TEXT, "
        "evidence_id TEXT, "
        "created_by TEXT NOT NULL, "
        "created_at REAL NOT NULL, "
        "updated_at REAL NOT NULL)",
        "CREATE INDEX IF NOT EXISTS ix_security_findings_demand ON security_findings(demand_id)",
        "CREATE INDEX IF NOT EXISTS ix_security_findings_card ON security_findings(card_id)",
    ],
    12: [
        "CREATE TABLE IF NOT EXISTS notifications("
        "id TEXT PRIMARY KEY, "
        "demand_id TEXT, "
        "item_kind TEXT NOT NULL CHECK (item_kind IN ('pending_gate','blocked_card','operator_mention')), "
        "item_ref TEXT NOT NULL, "
        "channel TEXT NOT NULL DEFAULT 'outbox', "
        "sent_at REAL NOT NULL, "
        "acknowledged_at REAL, "
        "batch_id TEXT)",
        "CREATE INDEX IF NOT EXISTS ix_notifications_demand ON notifications(demand_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_notifications_item ON notifications(item_kind, item_ref)",
    ],
    13: [
        "CREATE TABLE IF NOT EXISTS dispatcher_items("
        "id TEXT PRIMARY KEY, "
        "demand_id TEXT, "
        "card_id TEXT, "
        "parent_id TEXT, "
        "status TEXT NOT NULL CHECK (status IN ('waiting','queued','claimed','done','gave_up')), "
        "attempts INTEGER NOT NULL DEFAULT 0, "
        "max_attempts INTEGER NOT NULL DEFAULT 2, "
        "cooldown REAL NOT NULL DEFAULT 60, "
        "available_at REAL NOT NULL, "
        "claim_ttl REAL NOT NULL DEFAULT 300, "
        "claimed_by TEXT, "
        "claimed_at REAL, "
        "claim_expires_at REAL, "
        "last_error TEXT, "
        "created_at REAL NOT NULL, "
        "updated_at REAL NOT NULL)",
        "CREATE INDEX IF NOT EXISTS ix_dispatcher_items_demand ON dispatcher_items(demand_id)",
        "CREATE INDEX IF NOT EXISTS ix_dispatcher_items_status ON dispatcher_items(status, available_at)",
        "CREATE TABLE IF NOT EXISTS card_audits("
        "id TEXT PRIMARY KEY, "
        "demand_id TEXT NOT NULL, "
        "card_id TEXT NOT NULL, "
        "action TEXT NOT NULL CHECK (action IN ('unlock','retry','verify')), "
        "actor TEXT NOT NULL, "
        "reason TEXT, "
        "detail TEXT, "
        "created_at REAL NOT NULL)",
        "CREATE INDEX IF NOT EXISTS ix_card_audits_card ON card_audits(card_id, action)",
    ],
}


# FINDING-L16: explicit DOWN steps for the versions that added tables/columns, newest first per version.
# Rolling back drops that data, so Store.downgrade always writes a verified backup first.
_DOWNGRADES = {
    13: ["DROP TABLE IF EXISTS card_audits", "DROP TABLE IF EXISTS dispatcher_items"],
    12: ["DROP TABLE IF EXISTS notifications"],
    11: ["DROP TABLE IF EXISTS security_findings", "DROP TABLE IF EXISTS threat_models"],
    10: ["DROP TABLE IF EXISTS cycle_snapshots", "ALTER TABLE demands DROP COLUMN is_kit_cycle"],
    9: ["DROP TABLE IF EXISTS atlas_tech", "DROP TABLE IF EXISTS atlas_rules"],
}
MIN_DOWNGRADE = min(_DOWNGRADES) - 1


def _sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_kit_root(root: str | None) -> bool:
    """True when the project root is the Now U See Me kit repository itself (self-audit cycle)."""
    if not root:
        return False
    try:
        p = Path(root).resolve()
    except (OSError, ValueError):
        return False
    return any((p / rel).is_file() for rel in ("src/nowuseeme/schema.sql", "nowuseeme/schema.sql"))


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


_last = 0.0


def now() -> float:
    """Strictly increasing wall-clock timestamp within the process (orders events reliably)."""
    global _last
    t = time.time()
    _last = t if t > _last else _last + 1e-6
    return _last


class Store:
    def __init__(self, path: Path, backup_dir: Path | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.migrate(backup_dir)

    def close(self) -> None:
        self.conn.close()

    @contextlib.contextmanager
    def write(self):
        """Single-writer transaction (BEGIN IMMEDIATE)."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        else:
            self.conn.execute("COMMIT")

    def schema_version(self) -> int:
        try:
            row = self.conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        except sqlite3.OperationalError:
            return 0
        return int(row[0]) if row else 0

    def migrate(self, backup_dir: Path | None = None) -> None:
        current = self.schema_version()
        if current == SCHEMA_VERSION:
            self._self_heal()
            return
        if current > SCHEMA_VERSION:
            raise RuntimeError(f"database schema v{current} is newer than this version (v{SCHEMA_VERSION})")
        has_data = self.conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0] > 0
        if has_data and backup_dir is not None:
            backup_dir = Path(backup_dir)
            backup_dir.mkdir(parents=True, exist_ok=True)
            target = backup_dir / f"nowuseeme-v{current}-pre-migrate-{int(time.time())}.db"
            dst = sqlite3.connect(str(target))
            with dst:
                self.conn.backup(dst)
            dst.close()
            Path(str(target) + ".sha256").write_text(_sha_file(target), encoding="utf-8")
        sql = resources.files("nowuseeme").joinpath("schema.sql").read_text(encoding="utf-8")
        with self.write() as c:
            if current >= 1:
                for version in range(current + 1, SCHEMA_VERSION + 1):
                    for stmt in _UPGRADES.get(version, []):
                        if stmt.startswith("ALTER TABLE demands ADD COLUMN is_kit_cycle"):
                            # Partial legacy fixtures may lack demands (schema.sql creates it below);
                            # a database already at the latest shape already has the column.
                            cols = {r[1] for r in c.execute("PRAGMA table_info(demands)")}
                            if not cols or "is_kit_cycle" in cols:
                                continue
                        c.execute(stmt)
            for stmt in sql.split(";"):
                if stmt.strip():
                    c.execute(stmt)
            if current < 10:
                # M-05 backfill: demands already open on the kit repository become kit cycles.
                for row in c.execute("SELECT id, root FROM projects").fetchall():
                    if is_kit_root(row["root"]):
                        c.execute("UPDATE demands SET is_kit_cycle=1 WHERE project_id=?", (row["id"],))
            c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))

    def downgrade(self, to_version: int, backup_dir: Path) -> Path:
        """Roll the schema back to ``to_version`` (>= MIN_DOWNGRADE) for an older kit; returns the backup path.

        A consistent backup with its .sha256 sidecar is written before anything is dropped, so
        `now-u-see-me restore <backup>` brings the dropped data back.
        """
        current = self.schema_version()
        if not MIN_DOWNGRADE <= to_version < current:
            raise ValueError(f"cannot downgrade from v{current} to v{to_version} (supported down to v{MIN_DOWNGRADE})")
        backup_dir = Path(backup_dir)
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f"nowuseeme-v{current}-pre-downgrade-{int(time.time())}.db"
        dst = sqlite3.connect(str(target))
        with dst:
            self.conn.backup(dst)
        dst.close()
        Path(str(target) + ".sha256").write_text(_sha_file(target), encoding="utf-8")
        with self.write() as c:
            for version in range(current, to_version, -1):
                for stmt in _DOWNGRADES.get(version, []):
                    if stmt.startswith("ALTER TABLE demands DROP COLUMN"):
                        cols = {r[1] for r in c.execute("PRAGMA table_info(demands)")}
                        if "is_kit_cycle" not in cols:
                            continue
                    c.execute(stmt)
            c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(to_version),))
        return target

    def _self_heal(self) -> None:
        """FINDING-L22: a database already marked at the current version may still miss tables or columns
        (a migration that ran while the code was being edited). Add whatever is missing; never drop."""
        tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        sql = resources.files("nowuseeme").joinpath("schema.sql").read_text(encoding="utf-8")
        wanted = set(re.findall(r"CREATE TABLE IF NOT EXISTS\s+(\w+)", sql))
        missing_cols = []
        for stmts in _UPGRADES.values():
            for stmt in stmts:
                m = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", stmt)
                if m and m.group(1) in tables:
                    cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({m.group(1)})")}
                    if m.group(2) not in cols:
                        missing_cols.append(stmt)
        if not (wanted - tables) and not missing_cols:
            return
        with self.write() as c:
            for stmt in missing_cols:
                c.execute(stmt)
            for stmt in sql.split(";"):
                if stmt.strip():
                    c.execute(stmt)

    def integrity_ok(self) -> bool:
        return self.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
