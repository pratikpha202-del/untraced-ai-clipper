CREATE TABLE IF NOT EXISTS cleanup_confirmations (
  token TEXT PRIMARY KEY,
  admin_user_id TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  consumed_at TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cleanup_confirmations_expiry
  ON cleanup_confirmations(expires_at);
