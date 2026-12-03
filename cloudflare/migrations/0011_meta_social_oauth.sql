CREATE TABLE IF NOT EXISTS meta_oauth_states (
  state_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_meta_oauth_states_expiry ON meta_oauth_states(expires_at);
CREATE TABLE IF NOT EXISTS meta_social_tokens (
  user_id TEXT PRIMARY KEY,
  ciphertext TEXT NOT NULL,
  page_id TEXT NOT NULL,
  instagram_user_id TEXT NOT NULL,
  page_name TEXT NOT NULL DEFAULT '',
  instagram_username TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);
