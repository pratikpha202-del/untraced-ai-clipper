CREATE TABLE IF NOT EXISTS ai_image_daily_usage (
  usage_date TEXT PRIMARY KEY,
  image_count INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
