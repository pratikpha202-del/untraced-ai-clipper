CREATE TABLE IF NOT EXISTS comfyui_scene_jobs (
  job_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  scene_number INTEGER NOT NULL CHECK (scene_number > 0),
  prompt TEXT NOT NULL,
  reference_drive_file_ids_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL CHECK (status IN ('queued','claimed','completed','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  claim_token TEXT,
  lease_expires_at TEXT,
  drive_file_id TEXT,
  drive_file_name TEXT,
  output_sha256 TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(project_id, scene_number)
);
CREATE INDEX IF NOT EXISTS idx_comfyui_scene_jobs_claim
  ON comfyui_scene_jobs(status, lease_expires_at, created_at);
CREATE INDEX IF NOT EXISTS idx_comfyui_scene_jobs_project
  ON comfyui_scene_jobs(project_id, status);
