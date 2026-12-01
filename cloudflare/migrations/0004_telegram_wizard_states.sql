CREATE TABLE IF NOT EXISTS telegram_wizard_states (
  user_id TEXT PRIMARY KEY,
  state_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
