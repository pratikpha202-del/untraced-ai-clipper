CREATE TABLE IF NOT EXISTS flow_browser_sessions (
  user_id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
