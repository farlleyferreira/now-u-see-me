-- Now U See Me schema v1. All timestamps are unix epoch seconds (REAL).
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS projects(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, root TEXT NOT NULL, created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS demands(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, title TEXT NOT NULL,
  track TEXT CHECK (track IN ('lean','standard','reinforced')),
  phase TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('open','ready_for_merge','cancelled')),
  branch TEXT, risk_flags TEXT NOT NULL DEFAULT '[]', created_at REAL NOT NULL, closed_at REAL,
  wip_limit INTEGER NOT NULL DEFAULT 3,
  is_kit_cycle INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS card_deps(
  card_id TEXT NOT NULL,
  depends_on TEXT NOT NULL,
  PRIMARY KEY(card_id, depends_on));

CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, demand_id TEXT, author TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('message','consult','intervention','handoff','system','operator')),
  text TEXT NOT NULL, mentions TEXT, session_id TEXT, created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS decisions(
  id TEXT PRIMARY KEY, demand_id TEXT NOT NULL, gate TEXT NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('approved','rejected','approved_with_condition')),
  condition TEXT, actor TEXT NOT NULL, by_proxy INTEGER NOT NULL DEFAULT 0,
  message_id INTEGER, doc_version INTEGER, reason TEXT, created_at REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS ux_decisions_message ON decisions(message_id) WHERE message_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY AUTOINCREMENT, demand_id TEXT NOT NULL, kind TEXT NOT NULL, version INTEGER NOT NULL,
  content TEXT NOT NULL, sha256 TEXT NOT NULL, author TEXT NOT NULL, created_at REAL NOT NULL,
  UNIQUE(demand_id, kind, version));

CREATE TABLE IF NOT EXISTS cards(
  id TEXT PRIMARY KEY, demand_id TEXT NOT NULL, parent_id TEXT,
  level TEXT NOT NULL CHECK (level IN ('epic','task','subtask')),
  title TEXT NOT NULL, column_name TEXT NOT NULL, assignee TEXT,
  complexity TEXT, impact TEXT, risk TEXT, risk_dimension TEXT, justification TEXT,
  priority INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,
  is_evaluation INTEGER NOT NULL DEFAULT 0,
  blocked INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS criteria(
  id TEXT PRIMARY KEY, demand_id TEXT NOT NULL, card_id TEXT,
  source TEXT NOT NULL CHECK (source IN ('prd','trd')), text TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('open','verified','failed')), evidence_id TEXT, updated_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS transitions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, demand_id TEXT NOT NULL, card_id TEXT,
  from_state TEXT, to_state TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT, created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS evidence(
  id TEXT PRIMARY KEY, demand_id TEXT NOT NULL, card_id TEXT, kind TEXT NOT NULL,
  data BLOB NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL, truncated INTEGER NOT NULL DEFAULT 0,
  commit_sha TEXT, author TEXT, created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, demand_id TEXT, card_id TEXT, agent TEXT NOT NULL, session_id TEXT,
  provider TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER, cache_read INTEGER, cache_write INTEGER,
  duration_ms INTEGER,
  status TEXT NOT NULL CHECK (status IN ('ok','operational_failure','quality_failure')), created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS claims(
  id TEXT PRIMARY KEY, demand_id TEXT NOT NULL, agent TEXT NOT NULL, claim TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('file_line','commit','test','criterion','other')), ref TEXT,
  verdict TEXT CHECK (verdict IN ('verified','contradicted','unverifiable','no_evidence')), checked_at REAL);

CREATE TABLE IF NOT EXISTS deletions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ordered_by_message INTEGER, executed_by TEXT NOT NULL,
  scope TEXT NOT NULL, count INTEGER NOT NULL, created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS applied(key TEXT PRIMARY KEY, result TEXT, applied_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS checkpoints(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, event TEXT NOT NULL, tool TEXT, detail TEXT,
  created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS sessions(
  session_id TEXT PRIMARY KEY, agent TEXT NOT NULL, demand_id TEXT, card_id TEXT, created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS board_sessions(
  session_id TEXT PRIMARY KEY,
  operator_id TEXT NOT NULL DEFAULT 'default',
  port INTEGER UNIQUE NOT NULL,
  token TEXT NOT NULL,
  pid INTEGER NOT NULL,
  started_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS auto_sessions(
  id TEXT PRIMARY KEY,
  demand_id TEXT NOT NULL,
  agent TEXT NOT NULL,
  token TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('reserved','running','done','failed')),
  triggered_by_gate TEXT,
  created_at REAL NOT NULL,
  finished_at REAL);

CREATE TABLE IF NOT EXISTS atlas_rules(
  project_id TEXT NOT NULL,
  rule_id TEXT NOT NULL,
  text TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT '',
  demand_id TEXT,
  updated_at REAL NOT NULL,
  PRIMARY KEY(project_id, rule_id));

CREATE TABLE IF NOT EXISTS atlas_tech(
  project_id TEXT NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  deps TEXT NOT NULL DEFAULT '[]',
  last_seen_sha TEXT,
  demand_id TEXT,
  updated_at REAL NOT NULL,
  PRIMARY KEY(project_id, name));

CREATE TABLE IF NOT EXISTS threat_models(
  id TEXT PRIMARY KEY,
  demand_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  content TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  author TEXT NOT NULL,
  created_at REAL NOT NULL,
  UNIQUE(demand_id, version));

CREATE TABLE IF NOT EXISTS security_findings(
  id TEXT PRIMARY KEY,
  demand_id TEXT NOT NULL,
  card_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('secret','injection','authz','dependency','other')),
  severity TEXT NOT NULL CHECK (severity IN ('critical','high','medium','low')),
  status TEXT NOT NULL CHECK (status IN ('open','resolved','false_positive','accepted','redacted')),
  location TEXT,
  detail TEXT,
  acceptance_by TEXT,
  acceptance_note TEXT,
  evidence_id TEXT,
  created_by TEXT NOT NULL,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS cycle_snapshots(
  id TEXT PRIMARY KEY,
  demand_id TEXT NOT NULL REFERENCES demands(id),
  created_at TEXT NOT NULL,
  prd_md TEXT,
  trd_md TEXT,
  report_html TEXT,
  decisions_json TEXT);

CREATE INDEX IF NOT EXISTS ix_messages_demand ON messages(demand_id, id);
CREATE INDEX IF NOT EXISTS ix_cycle_snapshots_demand ON cycle_snapshots(demand_id);
CREATE INDEX IF NOT EXISTS ix_threat_models_demand ON threat_models(demand_id);
CREATE INDEX IF NOT EXISTS ix_security_findings_demand ON security_findings(demand_id);
CREATE INDEX IF NOT EXISTS ix_security_findings_card ON security_findings(card_id);
CREATE INDEX IF NOT EXISTS ix_atlas_rules_demand ON atlas_rules(demand_id);
CREATE INDEX IF NOT EXISTS ix_atlas_tech_demand ON atlas_tech(demand_id);
CREATE TABLE IF NOT EXISTS notifications(
  id TEXT PRIMARY KEY,
  demand_id TEXT,
  item_kind TEXT NOT NULL CHECK (item_kind IN ('pending_gate','blocked_card','operator_mention')),
  item_ref TEXT NOT NULL,
  channel TEXT NOT NULL DEFAULT 'outbox',
  sent_at REAL NOT NULL,
  acknowledged_at REAL,
  batch_id TEXT);

CREATE INDEX IF NOT EXISTS ix_notifications_demand ON notifications(demand_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_notifications_item ON notifications(item_kind, item_ref);
CREATE INDEX IF NOT EXISTS ix_cards_demand ON cards(demand_id);
CREATE INDEX IF NOT EXISTS ix_transitions_demand ON transitions(demand_id, id);

CREATE TABLE IF NOT EXISTS dispatcher_items(
  id TEXT PRIMARY KEY,
  demand_id TEXT,
  card_id TEXT,
  parent_id TEXT,
  status TEXT NOT NULL CHECK (status IN ('waiting','queued','claimed','done','gave_up')),
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 2,
  cooldown REAL NOT NULL DEFAULT 60,
  available_at REAL NOT NULL,
  claim_ttl REAL NOT NULL DEFAULT 300,
  claimed_by TEXT,
  claimed_at REAL,
  claim_expires_at REAL,
  last_error TEXT,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL);

CREATE INDEX IF NOT EXISTS ix_dispatcher_items_demand ON dispatcher_items(demand_id);
CREATE INDEX IF NOT EXISTS ix_dispatcher_items_status ON dispatcher_items(status, available_at);

CREATE TABLE IF NOT EXISTS card_audits(
  id TEXT PRIMARY KEY,
  demand_id TEXT NOT NULL,
  card_id TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('unlock','retry','verify')),
  actor TEXT NOT NULL,
  reason TEXT,
  detail TEXT,
  created_at REAL NOT NULL);

CREATE INDEX IF NOT EXISTS ix_card_audits_card ON card_audits(card_id, action);
