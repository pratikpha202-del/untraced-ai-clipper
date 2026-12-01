CREATE TABLE IF NOT EXISTS usage_events (
  request_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  project_id TEXT,
  model TEXT,
  usage_type TEXT NOT NULL DEFAULT 'script_generation',
  status TEXT NOT NULL,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  total_tokens INTEGER NOT NULL DEFAULT 0,
  error_code TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_events_created ON usage_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_events_user_created ON usage_events(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_events_project ON usage_events(project_id);
