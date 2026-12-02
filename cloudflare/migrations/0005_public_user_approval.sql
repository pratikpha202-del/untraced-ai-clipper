CREATE TABLE IF NOT EXISTS telegram_user_access (
  user_id TEXT PRIMARY KEY,
  access_status TEXT NOT NULL DEFAULT 'pending',
  instagram_status TEXT NOT NULL DEFAULT 'pending',
  youtube_status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  approved_at TEXT
);

CREATE TABLE IF NOT EXISTS telegram_admin_approval_requests (
  request_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  username TEXT NOT NULL DEFAULT '',
  first_name TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  reviewed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_telegram_approval_requests_pending
  ON telegram_admin_approval_requests(status, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_telegram_one_pending_request_per_user
  ON telegram_admin_approval_requests(user_id) WHERE status = 'pending';
