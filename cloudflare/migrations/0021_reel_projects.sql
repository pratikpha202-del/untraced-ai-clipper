CREATE TABLE IF NOT EXISTS reel_projects (
  project_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  status TEXT NOT NULL,
  source_file_id TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'mr',
  drive_file_id TEXT,
  drive_file_name TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reel_projects_owner_status
  ON reel_projects(user_id, status, updated_at);
