import test from "node:test";
import assert from "node:assert/strict";
import { persistCharacterAssetCheckpoint } from "../src/character_asset_storage.js";

test("character asset checkpoint writes one versioned character row without touching project_json", async () => {
  const writes = [];
  const db = {
    prepare(sql) {
      assert.match(sql, /INSERT INTO production_department_checkpoints/);
      assert.match(sql, /ON CONFLICT\(project_id, script_version, department, task_key\)/);
      assert.doesNotMatch(sql, /UPDATE projects|project_json/i);
      return {
        bind(...values) {
          return { async run() { writes.push(values); return { success: true }; } };
        }
      };
    }
  };
  const project = {
    project_id: "project-123",
    script: { status: "approved", script: "Approved Marathi story script." },
    production: {
      character_assets: { hero: { status: "ready", rig_parts: { head: { drive_file_id: "drive-head" } } } },
      character_asset_generation: { status: "in_progress", completed_characters: 1 }
    }
  };
  const saved = await persistCharacterAssetCheckpoint(
    { DB: db }, project, "hero", "ready",
    { character_asset: project.production.character_assets.hero, generation: project.production.character_asset_generation }
  );
  assert.equal(saved, true);
  assert.equal(writes.length, 1);
  assert.equal(writes[0][2], "character");
  assert.equal(writes[0][3], "character-hero");
  assert.equal(writes[0][4], "ready");
  assert.equal(JSON.parse(writes[0][5]).character_asset.rig_parts.head.drive_file_id, "drive-head");
  assert.match(writes[0][1], /^[a-f0-9]{64}$/);
});

test("missing approved script safely skips character checkpoint persistence", async () => {
  const saved = await persistCharacterAssetCheckpoint({ DB: {} }, { project_id: "p" }, "hero", "ready", {});
  assert.equal(saved, false);
});

test("checkpoint database errors do not fail the primary asset workflow", async () => {
  const originalWarn = console.warn;
  console.warn = () => {};
  try {
    const saved = await persistCharacterAssetCheckpoint(
      { DB: { prepare() { throw new Error("D1 unavailable"); } } },
      { project_id: "project-123", script: { script: "Approved script" } },
      "hero", "in_progress", { rig_parts: {} }
    );
    assert.equal(saved, false);
  } finally {
    console.warn = originalWarn;
  }
});
