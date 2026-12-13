CREATE TABLE IF NOT EXISTS studio_project_lock (
  lock_key TEXT PRIMARY KEY CHECK (lock_key = 'active'),
  project_type TEXT NOT NULL CHECK (project_type IN ('story', 'news', 'reels')),
  project_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
