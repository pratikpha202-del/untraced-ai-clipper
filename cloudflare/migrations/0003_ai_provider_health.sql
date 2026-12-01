CREATE TABLE IF NOT EXISTS ai_provider_health (
  provider TEXT PRIMARY KEY,
  cooldown_until TEXT,
  last_status TEXT,
  last_error TEXT,
  updated_at TEXT NOT NULL
);
