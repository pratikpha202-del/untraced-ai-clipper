CREATE TABLE IF NOT EXISTS commentary_projects (
  project_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  mode TEXT NOT NULL CHECK (mode IN ('news', 'deep')),
  topic TEXT NOT NULL,
  source_notes TEXT NOT NULL DEFAULT '',
  language TEXT NOT NULL DEFAULT 'Marathi',
  duration_seconds INTEGER NOT NULL,
  script TEXT NOT NULL,
  word_count INTEGER NOT NULL,
  provider TEXT,
  model TEXT,
  status TEXT NOT NULL DEFAULT 'awaiting_approval'
    CHECK (status IN ('awaiting_approval', 'approved', 'rejected', 'render_queued', 'rendering', 'rendered', 'failed')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_commentary_projects_user_status
  ON commentary_projects(user_id, status, updated_at);
