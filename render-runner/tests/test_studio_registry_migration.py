import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "cloudflare" / "migrations"


class StudioRegistryMigrationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for name in (
            "0001_create_projects.sql",
            "0019_commentary_projects.sql",
            "0023_commentary_progress.sql",
            "0024_commentary_drive_output.sql",
            "0025_commentary_status_lifecycle.sql",
            "0020_studio_project_lock.sql",
            "0021_reel_projects.sql",
            "0022_reel_duration.sql",
        ):
            self.db.executescript((MIGRATIONS / name).read_text(encoding="utf-8"))

    def tearDown(self):
        self.db.close()

    def apply_registry(self):
        self.db.executescript(
            (MIGRATIONS / "0026_studio_project_registry_and_jobs.sql").read_text(encoding="utf-8")
        )

    def test_migration_backfills_all_legacy_project_types_and_creates_live_triggers(self):
        now = "2026-12-15T00:00:00Z"
        story_json = '{"production":{"status":"rendering"},"telegram_status":{"percent":45}}'
        self.db.execute(
            "INSERT INTO projects (project_id,user_id,topic,status,created_at,updated_at,project_json) VALUES (?,?,?,?,?,?,?)",
            ("story-1", "u1", "Story", "rendering", now, now, story_json),
        )
        self.db.execute(
            "INSERT INTO commentary_projects (project_id,user_id,mode,topic,duration_seconds,script,word_count,status,created_at,updated_at,progress_percent,stage,last_error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("news-1", "u1", "news", "News", 60, "Script", 90, "rendering", now, now, 70, "news_render", "retrying"),
        )
        self.db.execute(
            "INSERT INTO projects (project_id,user_id,topic,status,created_at,updated_at,project_json) VALUES (?,?,?,?,?,?,?)",
            ("reel-created-1", "u1", "Topic Reel", "script_awaiting_approval", now, now,
             '{"content_mode":"reel_creator","reel_creator":{"mode":"topic"}}'),
        )
        self.db.execute(
            "INSERT INTO reel_projects (project_id,user_id,chat_id,status,source_file_id,language,duration_seconds,created_at,updated_at,error) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("reel-1", "u1", "123", "rendering", "source-file", "mr", 30, now, now, ""),
        )
        self.apply_registry()

        rows = {
            row["project_id"]: row
            for row in self.db.execute("SELECT * FROM studio_projects").fetchall()
        }
        self.assertEqual(rows["story-1"]["studio_type"], "story")
        self.assertEqual(rows["story-1"]["stage"], "rendering")
        self.assertEqual(rows["story-1"]["progress_percent"], 45)
        self.assertEqual(rows["reel-created-1"]["studio_type"], "reels")
        self.assertEqual(rows["news-1"]["studio_type"], "news")
        self.assertEqual(rows["news-1"]["stage"], "news_render")
        self.assertEqual(rows["news-1"]["last_error"], "retrying")
        self.assertEqual(rows["reel-1"]["studio_type"], "reels")

        self.db.execute(
            "UPDATE projects SET status=?,updated_at=?,project_json=? WHERE project_id=?",
            ("completed", "2026-12-15T01:00:00Z",
             '{"production":{"status":"complete"},"telegram_status":{"percent":100}}', "story-1"),
        )
        updated = self.db.execute("SELECT * FROM studio_projects WHERE project_id='story-1'").fetchone()
        self.assertEqual(updated["status"], "completed")
        self.assertEqual(updated["stage"], "complete")
        self.assertEqual(updated["progress_percent"], 100)

        self.db.execute(
            "INSERT INTO commentary_projects (project_id,user_id,mode,topic,duration_seconds,script,word_count,status,created_at,updated_at,progress_percent,stage,last_error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("deep-1", "u1", "deep", "Deep", 180, "Script", 300, "awaiting_approval", now, now, 5, "script_ready", ""),
        )
        deep = self.db.execute("SELECT * FROM studio_projects WHERE project_id='deep-1'").fetchone()
        self.assertEqual(deep["studio_type"], "deep")

        # A generated Reel must remain in Reels Studio through every project
        # status/JSON update, not silently fall back to Story Studio.
        self.db.execute("UPDATE studio_projects SET studio_type='story' WHERE project_id='reel-created-1'")
        self.db.execute(
            "UPDATE projects SET status=?,updated_at=?,project_json=? WHERE project_id=?",
            ("production_pack_generating", "2026-12-15T02:00:00Z",
             '{"content_mode":"reel_creator","production":{"status":"generating"}}', "reel-created-1"),
        )
        updated_reel = self.db.execute(
            "SELECT * FROM studio_projects WHERE project_id='reel-created-1'"
        ).fetchone()
        self.assertEqual(updated_reel["studio_type"], "reels")
        self.assertEqual(updated_reel["status"], "production_pack_generating")

    def test_per_project_lock_migration_preserves_active_projects_without_global_singleton(self):
        now = "2026-12-15T00:00:00Z"
        self.db.execute(
            "INSERT INTO projects (project_id,user_id,topic,status,created_at,updated_at,project_json) VALUES (?,?,?,?,?,?,?)",
            ("story-lock", "u1", "Story", "images_ready", now, now, "{}"),
        )
        self.db.execute(
            "INSERT INTO commentary_projects (project_id,user_id,mode,topic,duration_seconds,script,word_count,status,created_at,updated_at,progress_percent,stage,last_error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("news-lock", "u1", "news", "News", 60, "Script", 90, "rendering", now, now, 10, "news_render", ""),
        )
        self.db.execute(
            "INSERT INTO reel_projects (project_id,user_id,chat_id,status,source_file_id,language,duration_seconds,created_at,updated_at,error) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("reel-lock", "u1", "123", "rendering", "source-file", "mr", 30, now, now, ""),
        )
        self.db.execute(
            "INSERT INTO projects (project_id,user_id,topic,status,created_at,updated_at,project_json) VALUES (?,?,?,?,?,?,?)",
            ("reel-created-lock", "u1", "Topic Reel", "script_awaiting_approval", now, now,
             '{"content_mode":"reel_creator"}'),
        )
        self.apply_registry()
        self.db.execute(
            "INSERT INTO studio_project_lock (lock_key,project_type,project_id,user_id,created_at,updated_at) VALUES ('active','story','story-lock','u1',?,?)",
            (now, now),
        )
        self.db.executescript(
            (MIGRATIONS / "0027_per_project_studio_locks.sql").read_text(encoding="utf-8")
        )
        rows = self.db.execute("SELECT project_id,project_type FROM studio_project_locks ORDER BY project_id").fetchall()
        self.assertEqual({(row["project_id"], row["project_type"]) for row in rows}, {
            ("story-lock", "story"), ("news-lock", "news"), ("reel-lock", "reels"),
            ("reel-created-lock", "reels")
        })
        self.db.execute(
            "INSERT INTO studio_project_locks (project_id,project_type,user_id,created_at,updated_at) VALUES (?,?,?,?,?)",
            ("new-story", "story", "u1", now, now),
        )
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM studio_project_locks").fetchone()[0], 5)

    def test_job_ledger_enforces_status_and_idempotency_key(self):
        self.apply_registry()
        now = "2026-12-15T00:00:00Z"
        self.db.execute(
            "INSERT INTO studio_projects (project_id,owner_user_id,studio_type,source_table,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
            ("story-2", "u2", "story", "projects", "images_ready", now, now),
        )
        sql = """INSERT OR IGNORE INTO studio_jobs
          (job_id,project_id,owner_user_id,studio_type,stage,status,idempotency_key,created_at,updated_at)
          VALUES (?,?,?,?,?,'queued',?,?,?)"""
        self.db.execute(sql, ("job-1","story-2","u2","story","render","story-2:render:r1",now,now))
        self.db.execute(sql, ("job-2","story-2","u2","story","render","story-2:render:r1",now,now))
        count = self.db.execute("SELECT COUNT(*) FROM studio_jobs").fetchone()[0]
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
