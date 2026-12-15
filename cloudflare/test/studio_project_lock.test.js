import test from "node:test";
import assert from "node:assert/strict";
import { claimStudioProjectLock, releaseStudioProjectLock, inspectStudioProjectLock } from "../src/studio_project_lock.js";

function fakeDb() {
  const state = { lock: null, stories: new Map(), news: new Map(), reels: new Map() };
  return {
    state,
    prepare(sql) {
      let values = [];
      return {
        bind(...args) { values = args; return this; },
        async first() {
          if (sql.includes("FROM studio_project_lock")) return state.lock ? { ...state.lock } : null;
          if (sql.includes("FROM projects WHERE project_id")) {
            const row = state.stories.get(values[0]);
            return row ? { status: row.status } : null;
          }
          if (sql.includes("FROM commentary_projects WHERE project_id")) {
            const row = state.news.get(values[0]);
            return row ? { status: row.status } : null;
          }
          if (sql.includes("FROM reel_projects WHERE project_id")) {
            const row = state.reels.get(values[0]);
            return row ? { status: row.status } : null;
          }
          if (sql.includes("FROM projects WHERE status NOT IN")) {
            return [...state.stories.values()].find(row => !["video_approved","awaiting_metadata_approval","metadata_approved","published","completed","cancelled","cleanup_cancelled"].includes(row.status)) || null;
          }
          if (sql.includes("FROM commentary_projects WHERE status NOT IN")) {
            return [...state.news.values()].find(row => !["rejected","cancelled","completed","published","failed"].includes(row.status)) || null;
          }
          if (sql.includes("FROM reel_projects WHERE status NOT IN")) {
            return [...state.reels.values()].find(row => !["video_approved","rejected","cancelled","failed"].includes(row.status)) || null;
          }
          return null;
        },
        async run() {
          if (sql.includes("INSERT OR IGNORE INTO studio_project_lock")) {
            if (state.lock) return { meta: { changes: 0 } };
            state.lock = { project_type: values[0], project_id: values[1], user_id: values[2] };
            return { meta: { changes: 1 } };
          }
          if (sql.includes("DELETE FROM studio_project_lock")) {
            if (state.lock?.project_id === values[0]) { state.lock = null; return { meta: { changes: 1 } }; }
            return { meta: { changes: 0 } };
          }
          return { meta: { changes: 0 } };
        }
      };
    }
  };
}

test("only one Story, News or Reels project can own the global lock", async () => {
  const db = fakeDb();
  const first = await claimStudioProjectLock(db, "story", "story-1", "u1");
  assert.equal(first.acquired, true);
  db.state.stories.set("story-1", { project_id: "story-1", topic: "Story", status: "script_awaiting_approval" });
  const second = await claimStudioProjectLock(db, "news", "news-1", "u1");
  assert.equal(second.acquired, false);
  assert.equal(second.active.project_id, "story-1");
  assert.equal((await claimStudioProjectLock(db, "reels", "reels-1", "u1")).acquired, false);
});

test("terminal Story approval releases the old lock for the next project", async () => {
  const db = fakeDb();
  assert.equal((await claimStudioProjectLock(db, "story", "story-1", "u1")).acquired, true);
  db.state.stories.set("story-1", { project_id: "story-1", status: "script_awaiting_approval" });
  db.state.stories.get("story-1").status = "video_approved";
  assert.equal((await claimStudioProjectLock(db, "news", "news-1", "u1")).acquired, true);
  db.state.news.set("news-1", { project_id: "news-1", status: "awaiting_approval" });
  assert.equal((await inspectStudioProjectLock(db)).project_id, "news-1");
});

test("explicit release is scoped to the owning project", async () => {
  const db = fakeDb();
  await claimStudioProjectLock(db, "story", "story-1", "u1");
  db.state.stories.set("story-1", { project_id: "story-1", status: "script_awaiting_approval" });
  assert.equal(await releaseStudioProjectLock(db, "other-project"), false);
  assert.equal(await releaseStudioProjectLock(db, "story-1"), true);
  assert.equal(await inspectStudioProjectLock(db), null);
});

test("legacy active projects block a new lock before they are migrated", async () => {
  const db = fakeDb();
  db.state.stories.set("legacy-story", { project_id: "legacy-story", topic: "Legacy", status: "images_ready" });
  const result = await claimStudioProjectLock(db, "news", "news-1", "u1");
  assert.equal(result.acquired, false);
  assert.equal(result.active.project_id, "legacy-story");
});

test("terminal Reel states release the lock for the next project", async () => {
  const db = fakeDb();
  assert.equal((await claimStudioProjectLock(db, "reels", "reels-1", "u1")).acquired, true);
  db.state.reels.set("reels-1", { project_id: "reels-1", status: "rendering" });
  db.state.reels.get("reels-1").status = "video_approved";
  assert.equal((await claimStudioProjectLock(db, "news", "news-1", "u1")).acquired, true);
});

test("legacy active Reel projects block a new project before lock migration", async () => {
  const db = fakeDb();
  db.state.reels.set("legacy-reel", { project_id: "legacy-reel", status: "rendering" });
  const result = await claimStudioProjectLock(db, "news", "news-1", "u1");
  assert.equal(result.acquired, false);
  assert.equal(result.active.project_type, "reels");
  assert.equal(result.active.project_id, "legacy-reel");
});

test("Reels can use the same exclusive lock and must explicitly release it", async () => {
  const db = fakeDb();
  const result = await claimStudioProjectLock(db, "reels", "reels-1", "u1");
  assert.equal(result.acquired, true);
  assert.equal(result.active.project_type, "reels");
  assert.equal(await releaseStudioProjectLock(db, "reels-1"), true);
});

test("orphaned News lock is reclaimed after its project row was removed by cleanup", async () => {
  const db = fakeDb();
  db.state.lock = { project_type: "news", project_id: "2531f8a9-f40c-4ac4-8f4f-55885de68612", user_id: "u1" };
  assert.equal(await inspectStudioProjectLock(db), null);
  assert.equal(db.state.lock, null);
  const next = await claimStudioProjectLock(db, "story", "fresh-story", "u1");
  assert.equal(next.acquired, true);
});

test("failed legacy News projects do not block a new project", async () => {
  const db = fakeDb();
  db.state.news.set("failed-news", { project_id: "failed-news", topic: "Failed", status: "failed" });
  const result = await claimStudioProjectLock(db, "story", "fresh-story", "u1");
  assert.equal(result.acquired, true);
});
