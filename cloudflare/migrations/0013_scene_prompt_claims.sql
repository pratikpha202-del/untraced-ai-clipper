CREATE TABLE IF NOT EXISTS scene_prompt_claims (
  project_id TEXT NOT NULL,
  scene_number INTEGER NOT NULL CHECK (scene_number > 0),
  claim_token TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('claimed', 'pending', 'completed')),
  lease_expires_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (project_id, scene_number)
);
CREATE INDEX IF NOT EXISTS idx_scene_prompt_claims_lease
  ON scene_prompt_claims(status, lease_expires_at);
