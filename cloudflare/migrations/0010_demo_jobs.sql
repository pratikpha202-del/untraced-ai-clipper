CREATE TABLE IF NOT EXISTS demo_jobs (
  id TEXT PRIMARY KEY,
  chat_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  created_at TEXT NOT NULL,
  claimed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_demo_jobs_status_created
  ON demo_jobs(status, created_at);
