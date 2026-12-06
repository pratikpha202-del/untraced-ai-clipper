CREATE TABLE IF NOT EXISTS production_workflow_locks (
  project_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  active_stage TEXT NOT NULL,
  lease_expires_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_production_workflow_locks_expiry
  ON production_workflow_locks(lease_expires_at);
