-- Expand News lifecycle statuses without losing existing projects or Drive checkpoints.
-- SQLite requires rebuilding the table to change its CHECK constraint.
PRAGMA foreign_keys=OFF;
BEGIN TRANSACTION;

ALTER TABLE commentary_projects RENAME TO commentary_projects_legacy;

CREATE TABLE commentary_projects (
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
    CHECK (status IN (
      'awaiting_approval', 'approved', 'rejected',
      'render_queued', 'rendering', 'rendered', 'failed',
      'awaiting_video_approval', 'video_rejected',
      'cancel_requested', 'cancelled', 'completed', 'published'
    )),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  progress_percent INTEGER NOT NULL DEFAULT 0,
  stage TEXT NOT NULL DEFAULT 'script_saved',
  last_error TEXT,
  drive_file_id TEXT,
  drive_file_name TEXT
);

INSERT INTO commentary_projects (
  project_id, user_id, mode, topic, source_notes, language, duration_seconds,
  script, word_count, provider, model, status, created_at, updated_at,
  progress_percent, stage, last_error, drive_file_id, drive_file_name
)
SELECT
  project_id, user_id, mode, topic, source_notes, language, duration_seconds,
  script, word_count, provider, model, status, created_at, updated_at,
  COALESCE(progress_percent, 0), COALESCE(stage, 'script_saved'), last_error,
  drive_file_id, drive_file_name
FROM commentary_projects_legacy;

DROP TABLE commentary_projects_legacy;

CREATE INDEX IF NOT EXISTS idx_commentary_projects_user_status
  ON commentary_projects(user_id, status, updated_at);

COMMIT;
PRAGMA foreign_keys=ON;
