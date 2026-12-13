import test from "node:test";
import assert from "node:assert/strict";
import { resumePausedCharacterAssetProjects, resumeStaleCharacterAssetProjects, resumePausedCharacterReferenceProjects } from "../src/character_asset_recovery.js";

const NOW = new Date("2026-12-07T00:02:00.000Z");

function envWithRows(rows, create = async () => {}) {
  const queries = [];
  const workflows = [];
  return {
    queries,
    workflows,
    env: {
      DB: {
        prepare(sql) {
          return {
            bind(...values) {
              queries.push({ sql, values });
              return { all: async () => ({ results: rows }) };
            }
          };
        }
      },
      TELEGRAM_WORKFLOW: {
        async create(input) {
          workflows.push(input);
          await create(input);
        }
      }
    }
  };
}

test("daily Neuron reset queues one private /render workflow for paused rig assets", async () => {
  const { env, queries, workflows } = envWithRows([
    { project_id: "project_horror_123", user_id: "123456789" }
  ]);
  const result = await resumePausedCharacterAssetProjects(env, NOW);
  assert.deepEqual(result, { checked: 1, queued: 1 });
  assert.match(queries[0].sql, /paused_daily_neuron_limit/);
  assert.match(queries[0].sql, /character_asset_generation\.paused_at/);
  assert.match(queries[0].sql, /character_asset_generation\.daily_limit_neurons/);
  assert.match(queries[0].sql, /character_asset_generation\.retryable/);
  assert.match(queries[0].sql, /character_asset_generation\.last_error/);
  assert.deepEqual(queries[0].values, ["2026-12-07"]);
  assert.equal(workflows.length, 1);
  assert.equal(workflows[0].id, "resume-character-assets-project_horror_123-2026-12-07");
  assert.equal(workflows[0].params.update.message.text, "/render");
  assert.equal(workflows[0].params.update.message.chat.type, "private");
  assert.equal(workflows[0].params.update.message.chat.id, 123456789);
  assert.equal(workflows[0].params.update.message.from.id, 123456789);
});

test("daily resume skips invalid owners and ignores duplicate workflow IDs", async () => {
  const { env, workflows } = envWithRows([
    { project_id: "bad_owner", user_id: "not-a-number" },
    { project_id: "already_queued", user_id: "123456789" }
  ], async () => { throw new Error("workflow already exists"); });
  const result = await resumePausedCharacterAssetProjects(env, NOW);
  assert.deepEqual(result, { checked: 2, queued: 0 });
  assert.equal(workflows.length, 1);
  assert.equal(workflows[0].id, "resume-character-assets-already_queued-2026-12-07");
});

test("daily resume is a no-op when D1 or the Telegram Workflow binding is absent", async () => {
  assert.deepEqual(await resumePausedCharacterAssetProjects({}, NOW), { checked: 0, queued: 0 });
  assert.deepEqual(await resumePausedCharacterAssetProjects({ DB: {} }, NOW), { checked: 0, queued: 0 });
});


test("stale Character Agent recovery queues one /render for the exact old checkpoint", async () => {
  const queries = [];
  const workflows = [];
  const env = {
    DB: {
      prepare(sql) {
        return { bind(...values) { queries.push({ sql, values }); return { all: async () => ({ results: [
          { project_id: "project_horror_123", user_id: "123456789", checkpoint_at: "2026-12-07T10:20:00.000Z" }
        ] }) }; } };
      }
    },
    TELEGRAM_WORKFLOW: { async create(input) { workflows.push(input); } }
  };
  const result = await resumeStaleCharacterAssetProjects(env, new Date("2026-12-07T11:10:00.000Z"));
  assert.deepEqual(result, { checked: 1, queued: 1 });
  assert.match(queries[0].sql, /character_asset_generation\.status/);
  assert.match(queries[0].sql, /production\.scenes/);
  assert.match(queries[0].sql, /lease_expires_at/);
  assert.match(queries[0].sql, /user_latest_projects active/);
  assert.match(queries[0].sql, /user_latest_projects active/);
  assert.match(queries[0].sql, /google_drive_tokens/);
  assert.ok(queries[0].sql.includes("$.images.qc.status') IN ('passed', 'deferred')"));
  assert.ok(queries[0].sql.includes("$.qc.status'), '') NOT IN ('passed', 'deferred')"));
  assert.equal(queries[0].values[0], "2026-12-07T10:40:00.000Z");
  assert.equal(workflows.length, 1);
  assert.equal(workflows[0].params.update.message.text, "/render");
  assert.equal(workflows[0].id, "resume-rig-project_horror_123-20261207T102000000Z");
});

test("stale Character Agent recovery ignores duplicate checkpoint workflow IDs", async () => {
  const env = {
    DB: {
      prepare() { return { bind() { return { all: async () => ({ results: [
        { project_id: "project_horror_123", user_id: "123456789", checkpoint_at: "2026-12-07T10:20:00.000Z" }
      ] }) }; } }; }
    },
    TELEGRAM_WORKFLOW: { async create() { throw new Error("workflow already exists"); } }
  };
  const result = await resumeStaleCharacterAssetProjects(env, new Date("2026-12-07T11:10:00.000Z"));
  assert.deepEqual(result, { checked: 1, queued: 0 });
});


test("daily Neuron reset resumes paused canonical character references without requiring scene images", async () => {
  const { env, queries, workflows } = envWithRows([
    { project_id: "project_reference_123", user_id: "123456789" }
  ]);
  const result = await resumePausedCharacterReferenceProjects(env, NOW);
  assert.deepEqual(result, { checked: 1, queued: 1 });
  assert.match(queries[0].sql, /character_references\.status/);
  assert.match(queries[0].sql, /character_references\.paused_at/);
  assert.match(queries[0].sql, /character_references\.daily_limit_neurons/);
  assert.match(queries[0].sql, /character_references\.retryable/);
  assert.match(queries[0].sql, /character_references\.last_error/);
  assert.match(queries[0].sql, /character_bible\.characters/);
  assert.doesNotMatch(queries[0].sql, /production\.scenes/);
  assert.deepEqual(queries[0].values, ["2026-12-07"]);
  assert.equal(workflows.length, 1);
  assert.equal(workflows[0].id, "resume-character-references-project_reference_123-2026-12-07");
  assert.equal(workflows[0].params.update.message.text, "/render");
  assert.equal(workflows[0].params.update.message.chat.type, "private");
  assert.equal(workflows[0].params.update.message.chat.id, 123456789);
});

test("daily canonical reference resume skips invalid project and owner identifiers", async () => {
  const { env, workflows } = envWithRows([
    { project_id: "bad-id", user_id: "123456789" },
    { project_id: "project_reference_123", user_id: "not-a-number" }
  ]);
  const result = await resumePausedCharacterReferenceProjects(env, NOW);
  assert.deepEqual(result, { checked: 2, queued: 0 });
  assert.equal(workflows.length, 0);
});

test("daily canonical reference resume is a no-op without required bindings", async () => {
  assert.deepEqual(await resumePausedCharacterReferenceProjects({}, NOW), { checked: 0, queued: 0 });
  assert.deepEqual(await resumePausedCharacterReferenceProjects({ DB: {} }, NOW), { checked: 0, queued: 0 });
});
