-- Replace the singleton Studio lock with independent per-project locks.
-- Keep the legacy singleton table for rollback; new code uses this table only.

CREATE TABLE IF NOT EXISTS studio_project_locks (
  project_id TEXT PRIMARY KEY,
  project_type TEXT NOT NULL CHECK (project_type IN ('story', 'news', 'deep', 'reels')),
  user_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_studio_project_locks_owner
  ON studio_project_locks(user_id, updated_at DESC);

-- Preserve the currently locked project, if any.
INSERT OR IGNORE INTO studio_project_locks (project_id, project_type, user_id, created_at, updated_at)
SELECT project_id, project_type, user_id, created_at, updated_at
FROM studio_project_lock
WHERE lock_key = 'active';

-- Import legacy active projects as independent locks. They no longer block
-- creation of unrelated projects; each lock is released by its own lifecycle.
INSERT OR IGNORE INTO studio_project_locks (project_id, project_type, user_id, created_at, updated_at)
SELECT project_id,
       CASE WHEN json_extract(project_json, '$.content_mode') = 'reel_creator' THEN 'reels' ELSE 'story' END,
       user_id, created_at, updated_at
FROM projects
WHERE status NOT IN ('script_rejected','rejected','video_approved','awaiting_metadata_approval','metadata_approved','published','completed','cancelled','cleanup_cancelled');

INSERT OR IGNORE INTO studio_project_locks (project_id, project_type, user_id, created_at, updated_at)
SELECT project_id, mode, user_id, created_at, updated_at
FROM commentary_projects
WHERE status NOT IN ('rejected','cancelled','completed','published','failed');

INSERT OR IGNORE INTO studio_project_locks (project_id, project_type, user_id, created_at, updated_at)
SELECT project_id, 'reels', user_id, created_at, updated_at
FROM reel_projects
WHERE status NOT IN ('video_approved','rejected','cancelled','failed');
