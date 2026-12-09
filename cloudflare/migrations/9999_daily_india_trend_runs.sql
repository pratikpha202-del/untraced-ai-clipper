CREATE TABLE IF NOT EXISTS daily_trend_runs (
  day_key TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  status TEXT NOT NULL,
  started_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  topic_count INTEGER NOT NULL DEFAULT 0,
  script_count INTEGER NOT NULL DEFAULT 0,
  error TEXT
);

CREATE INDEX IF NOT EXISTS idx_daily_trend_runs_status_updated
  ON daily_trend_runs(status, updated_at);
