-- Shared project registry and idempotent job ledger.
-- Legacy projects/commentary_projects/reel_projects remain the source of truth
-- during migration; this registry is a compatibility index for unified control.

CREATE TABLE IF NOT EXISTS studio_projects (
  project_id TEXT PRIMARY KEY,
  owner_user_id TEXT NOT NULL,
  studio_type TEXT NOT NULL CHECK (studio_type IN ('story', 'news', 'deep', 'reels')),
  source_table TEXT NOT NULL CHECK (source_table IN ('projects', 'commentary_projects', 'reel_projects')),
  status TEXT NOT NULL,
  stage TEXT NOT NULL DEFAULT '',
  progress_percent INTEGER NOT NULL DEFAULT 0 CHECK (progress_percent BETWEEN 0 AND 100),
  current_job_id TEXT,
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_studio_projects_owner_updated
  ON studio_projects(owner_user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_studio_projects_type_status
  ON studio_projects(studio_type, status, updated_at DESC);

CREATE TABLE IF NOT EXISTS studio_jobs (
  job_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  owner_user_id TEXT NOT NULL,
  studio_type TEXT NOT NULL CHECK (studio_type IN ('story', 'news', 'deep', 'reels')),
  stage TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'cancel_requested', 'succeeded', 'failed', 'cancelled')),
  idempotency_key TEXT NOT NULL UNIQUE,
  payload_json TEXT NOT NULL DEFAULT '{}',
  result_json TEXT NOT NULL DEFAULT '{}',
  attempt_count INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  lease_owner TEXT,
  lease_expires_at TEXT,
  heartbeat_at TEXT,
  cancel_requested_at TEXT,
  error_code TEXT,
  error_message TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_studio_jobs_queue
  ON studio_jobs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_studio_jobs_project
  ON studio_jobs(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_studio_jobs_lease
  ON studio_jobs(status, lease_expires_at);

CREATE TABLE IF NOT EXISTS studio_project_events (
  event_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  job_id TEXT,
  event_type TEXT NOT NULL,
  stage TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '',
  message TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_studio_project_events_project
  ON studio_project_events(project_id, created_at DESC);

-- Backfill the unified registry without modifying or deleting legacy rows.
INSERT OR IGNORE INTO studio_projects
  (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, created_at, updated_at)
SELECT project_id, user_id,
       CASE WHEN json_extract(project_json, '$.content_mode') = 'reel_creator' THEN 'reels' ELSE 'story' END,
       'projects', status,
       COALESCE(json_extract(project_json, '$.production.status'), status),
       COALESCE(CAST(json_extract(project_json, '$.telegram_status.percent') AS INTEGER), 0),
       created_at, updated_at
FROM projects;

INSERT OR IGNORE INTO studio_projects
  (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, last_error, created_at, updated_at)
SELECT project_id, user_id, mode, 'commentary_projects', status,
       COALESCE(stage, status), MAX(0, MIN(100, COALESCE(progress_percent, 0))),
       COALESCE(last_error, ''), created_at, updated_at
FROM commentary_projects;

INSERT OR IGNORE INTO studio_projects
  (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, created_at, updated_at)
SELECT project_id, user_id, 'reels', 'reel_projects', status, status, 0, created_at, updated_at
FROM reel_projects;

-- Keep the unified registry synchronized while legacy tables remain authoritative.
CREATE TRIGGER IF NOT EXISTS trg_studio_registry_projects_insert
AFTER INSERT ON projects
BEGIN
  INSERT INTO studio_projects
    (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, last_error, created_at, updated_at)
  VALUES (
    NEW.project_id, NEW.user_id,
    CASE WHEN json_extract(NEW.project_json, '$.content_mode') = 'reel_creator' THEN 'reels' ELSE 'story' END,
    'projects', NEW.status,
    COALESCE(json_extract(NEW.project_json, '$.production.status'),
             json_extract(NEW.project_json, '$.render.status'), NEW.status),
    MAX(0, MIN(100, COALESCE(CAST(json_extract(NEW.project_json, '$.telegram_status.percent') AS INTEGER), 0))),
    COALESCE(json_extract(NEW.project_json, '$.render.error'), ''),
    NEW.created_at, NEW.updated_at
  )
  ON CONFLICT(project_id) DO UPDATE SET
    owner_user_id = excluded.owner_user_id, studio_type = excluded.studio_type, status = excluded.status, stage = excluded.stage,
    progress_percent = excluded.progress_percent, last_error = excluded.last_error,
    updated_at = excluded.updated_at;
END;

CREATE TRIGGER IF NOT EXISTS trg_studio_registry_projects_update
AFTER UPDATE OF user_id, status, updated_at, project_json ON projects
BEGIN
  INSERT INTO studio_projects
    (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, last_error, created_at, updated_at)
  VALUES (
    NEW.project_id, NEW.user_id,
    CASE WHEN json_extract(NEW.project_json, '$.content_mode') = 'reel_creator' THEN 'reels' ELSE 'story' END,
    'projects', NEW.status,
    COALESCE(json_extract(NEW.project_json, '$.production.status'),
             json_extract(NEW.project_json, '$.render.status'), NEW.status),
    MAX(0, MIN(100, COALESCE(CAST(json_extract(NEW.project_json, '$.telegram_status.percent') AS INTEGER), 0))),
    COALESCE(json_extract(NEW.project_json, '$.render.error'), ''),
    NEW.created_at, NEW.updated_at
  )
  ON CONFLICT(project_id) DO UPDATE SET
    owner_user_id = excluded.owner_user_id, studio_type = excluded.studio_type,
    source_table = excluded.source_table, status = excluded.status, stage = excluded.stage,
    progress_percent = excluded.progress_percent, last_error = excluded.last_error,
    updated_at = excluded.updated_at;
END;

CREATE TRIGGER IF NOT EXISTS trg_studio_registry_commentary_insert
AFTER INSERT ON commentary_projects
BEGIN
  INSERT INTO studio_projects
    (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, last_error, created_at, updated_at)
  VALUES (
    NEW.project_id, NEW.user_id, NEW.mode, 'commentary_projects', NEW.status,
    COALESCE(NEW.stage, NEW.status), MAX(0, MIN(100, COALESCE(NEW.progress_percent, 0))),
    COALESCE(NEW.last_error, ''), NEW.created_at, NEW.updated_at
  )
  ON CONFLICT(project_id) DO UPDATE SET
    owner_user_id = excluded.owner_user_id, studio_type = excluded.studio_type,
    status = excluded.status, stage = excluded.stage, progress_percent = excluded.progress_percent,
    last_error = excluded.last_error, updated_at = excluded.updated_at;
END;

CREATE TRIGGER IF NOT EXISTS trg_studio_registry_commentary_update
AFTER UPDATE OF user_id, mode, status, stage, progress_percent, last_error, updated_at ON commentary_projects
BEGIN
  INSERT INTO studio_projects
    (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, last_error, created_at, updated_at)
  VALUES (
    NEW.project_id, NEW.user_id, NEW.mode, 'commentary_projects', NEW.status,
    COALESCE(NEW.stage, NEW.status), MAX(0, MIN(100, COALESCE(NEW.progress_percent, 0))),
    COALESCE(NEW.last_error, ''), NEW.created_at, NEW.updated_at
  )
  ON CONFLICT(project_id) DO UPDATE SET
    owner_user_id = excluded.owner_user_id, studio_type = excluded.studio_type,
    status = excluded.status, stage = excluded.stage, progress_percent = excluded.progress_percent,
    last_error = excluded.last_error, updated_at = excluded.updated_at;
END;

CREATE TRIGGER IF NOT EXISTS trg_studio_registry_reels_insert
AFTER INSERT ON reel_projects
BEGIN
  INSERT INTO studio_projects
    (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, last_error, created_at, updated_at)
  VALUES (
    NEW.project_id, NEW.user_id, 'reels', 'reel_projects', NEW.status,
    NEW.status, 0, COALESCE(NEW.error, ''), NEW.created_at, NEW.updated_at
  )
  ON CONFLICT(project_id) DO UPDATE SET
    owner_user_id = excluded.owner_user_id, status = excluded.status,
    stage = excluded.stage, last_error = excluded.last_error, updated_at = excluded.updated_at;
END;

CREATE TRIGGER IF NOT EXISTS trg_studio_registry_reels_update
AFTER UPDATE OF user_id, status, error, updated_at ON reel_projects
BEGIN
  INSERT INTO studio_projects
    (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, last_error, created_at, updated_at)
  VALUES (
    NEW.project_id, NEW.user_id, 'reels', 'reel_projects', NEW.status,
    NEW.status, 0, COALESCE(NEW.error, ''), NEW.created_at, NEW.updated_at
  )
  ON CONFLICT(project_id) DO UPDATE SET
    owner_user_id = excluded.owner_user_id, status = excluded.status,
    stage = excluded.stage, last_error = excluded.last_error, updated_at = excluded.updated_at;
END;
