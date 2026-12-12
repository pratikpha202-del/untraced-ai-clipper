-- Independent, versioned department checkpoints avoid lost updates when
-- specialist agents write concurrently. The legacy project_json remains the
-- user-facing aggregate; workers can persist their own outputs in this table.
CREATE TABLE IF NOT EXISTS production_department_checkpoints (
  project_id TEXT NOT NULL,
  script_version TEXT NOT NULL,
  department TEXT NOT NULL,
  task_key TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  checkpoint_json TEXT NOT NULL DEFAULT '{}',
  attempt INTEGER NOT NULL DEFAULT 0,
  lease_token TEXT,
  lease_expires_at TEXT,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (project_id, script_version, department, task_key)
);
CREATE INDEX IF NOT EXISTS idx_department_checkpoints_project
  ON production_department_checkpoints (project_id, script_version, department, status);
