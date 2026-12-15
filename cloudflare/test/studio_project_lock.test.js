import test from "node:test";
import assert from "node:assert/strict";
import { claimStudioProjectLock, releaseStudioProjectLock, inspectStudioProjectLock, listStudioProjectLocks } from "../src/studio_project_lock.js";

function fakeDb() {
  const state = { locks: new Map(), stories: new Map(), news: new Map(), reels: new Map() };
  return {
    state,
    prepare(sql) {
      let values = [];
      return {
        bind(...args) { values = args; return this; },
        async first() {
          if (sql.includes("FROM studio_project_locks WHERE project_id")) {
            const row = state.locks.get(values[0]);
            return row ? { ...row } : null;
          }
          if (sql.includes("FROM projects WHERE project_id")) {
            const row = state.stories.get(values[0]); return row ? { status: row.status } : null;
          }
          if (sql.includes("FROM commentary_projects WHERE project_id")) {
            const row = state.news.get(values[0]); return row ? { status: row.status } : null;
          }
          if (sql.includes("FROM reel_projects WHERE project_id")) {
            const row = state.reels.get(values[0]); return row ? { status: row.status } : null;
          }
          return null;
        },
        async all() {
          if (sql.includes("FROM studio_project_locks WHERE user_id")) {
            return { results: [...state.locks.values()].filter((row) => row.user_id === values[0]).map((row) => ({ ...row })) };
          }
          if (sql.includes("FROM studio_project_locks ORDER BY")) {
            return { results: [...state.locks.values()].map((row) => ({ ...row })).sort((a,b) => b.updated_at.localeCompare(a.updated_at)) };
          }
          return { results: [] };
        },
        async run() {
          if (sql.includes("INSERT OR IGNORE INTO studio_project_locks")) {
            const [projectId, projectType, userId, createdAt, updatedAt] = values;
            if (state.locks.has(projectId)) return { meta: { changes: 0 } };
            state.locks.set(projectId, { project_type: projectType, project_id: projectId, user_id: userId, created_at: createdAt, updated_at: updatedAt });
            return { meta: { changes: 1 } };
          }
          if (sql.includes("DELETE FROM studio_project_locks")) {
            const projectId = values[0];
            const row = state.locks.get(projectId);
            if (row && (values.length < 2 || row.user_id === values[1])) {
              state.locks.delete(projectId); return { meta: { changes: 1 } };
            }
            return { meta: { changes: 0 } };
          }
          return { meta: { changes: 0 } };
        }
      };
    }
  };
}

test("Story, News, Deep and Reels projects acquire independent locks", async () => {
  const db = fakeDb();
  for (const [type,id] of [["story","story-1"],["news","news-1"],["deep","deep-1"],["reels","reel-1"]]) {
    assert.equal((await claimStudioProjectLock(db, type, id, "u1")).acquired, true);
  }
  db.state.stories.set("story-1", { status: "images_ready" });
  db.state.news.set("news-1", { status: "rendering" });
  db.state.news.set("deep-1", { status: "awaiting_approval" });
  db.state.reels.set("reel-1", { status: "rendering" });
  assert.equal(db.state.locks.size, 4);
  assert.equal((await listStudioProjectLocks(db, "u1")).length, 4);
});

test("the same project lock is idempotent but cannot be claimed by another owner", async () => {
  const db = fakeDb();
  const first = await claimStudioProjectLock(db, "story", "story-1", "u1");
  db.state.stories.set("story-1", { status: "images_ready" });
  const again = await claimStudioProjectLock(db, "story", "story-1", "u1");
  const other = await claimStudioProjectLock(db, "story", "story-1", "u2");
  assert.equal(first.acquired, true);
  assert.equal(again.acquired, true);
  assert.equal(other.acquired, false);
  assert.equal(other.active.user_id, "u1");
  assert.equal(db.state.locks.size, 1);
});

test("terminal projects release only their own lock before re-claim", async () => {
  const db = fakeDb();
  await claimStudioProjectLock(db, "story", "story-1", "u1");
  await claimStudioProjectLock(db, "news", "news-1", "u1");
  db.state.stories.set("story-1", { status: "script_awaiting_approval" });
  db.state.news.set("news-1", { status: "awaiting_approval" });
  db.state.stories.get("story-1").status = "video_approved";
  const reclaimed = await claimStudioProjectLock(db, "story", "story-1", "u1");
  assert.equal(reclaimed.acquired, true);
  assert.equal(db.state.locks.has("news-1"), true);
});

test("explicit release is scoped to the requested project", async () => {
  const db = fakeDb();
  await claimStudioProjectLock(db, "story", "story-1", "u1");
  await claimStudioProjectLock(db, "reels", "reel-1", "u1");
  assert.equal(await releaseStudioProjectLock(db, "other-project"), false);
  assert.equal(await releaseStudioProjectLock(db, "story-1"), true);
  assert.equal(db.state.locks.has("reel-1"), true);
});

test("inspect removes orphaned locks and returns the latest active project", async () => {
  const db = fakeDb();
  await claimStudioProjectLock(db, "news", "news-orphan", "u1");
  await claimStudioProjectLock(db, "story", "story-live", "u1");
  db.state.stories.set("story-live", { status: "images_ready" });
  assert.equal((await inspectStudioProjectLock(db)).project_id, "story-live");
  assert.equal(db.state.locks.has("news-orphan"), false);
});

test("unrelated legacy active projects no longer block a new per-project lock", async () => {
  const db = fakeDb();
  db.state.stories.set("legacy-story", { project_id: "legacy-story", status: "images_ready" });
  db.state.news.set("legacy-news", { project_id: "legacy-news", status: "rendering" });
  const result = await claimStudioProjectLock(db, "reels", "new-reel", "u1");
  assert.equal(result.acquired, true);
  assert.equal(db.state.locks.has("new-reel"), true);
});

test("terminal Reel states are pruned without affecting other Studio locks", async () => {
  const db = fakeDb();
  await claimStudioProjectLock(db, "reels", "reel-1", "u1");
  await claimStudioProjectLock(db, "deep", "deep-1", "u1");
  db.state.reels.set("reel-1", { status: "video_approved" });
  db.state.news.set("deep-1", { status: "awaiting_approval" });
  const rows = await listStudioProjectLocks(db);
  assert.deepEqual(rows.map((row) => row.project_id), ["deep-1"]);
});

test("generated Reel projects use the projects table for terminal lock checks", async () => {
  const db = fakeDb();
  db.state.stories.set("reel-generated", { status: "script_awaiting_approval" });
  await claimStudioProjectLock(db, "reels", "reel-generated", "u1");
  assert.equal((await listStudioProjectLocks(db, "u1")).length, 1);
  db.state.stories.set("reel-generated", { status: "completed" });
  assert.equal((await listStudioProjectLocks(db, "u1")).length, 0);
});
