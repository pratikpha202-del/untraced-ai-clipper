ALTER TABLE commentary_projects ADD COLUMN progress_percent INTEGER NOT NULL DEFAULT 0;
ALTER TABLE commentary_projects ADD COLUMN stage TEXT NOT NULL DEFAULT 'script_saved';
ALTER TABLE commentary_projects ADD COLUMN last_error TEXT;
