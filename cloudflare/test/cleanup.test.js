import test from "node:test";
import assert from "node:assert/strict";
import { buildCleanedProjectSnapshot } from "../src/cleanup.js";

test("cleanup snapshot removes project temporaries but preserves reusable character bible and rig asset references", () => {
  const assets = {
    char_1: {
      status: "ready",
      reference: { drive_file_id: "reference-file-id" },
      manifest: { drive_file_id: "manifest-file-id" },
      rig_parts: { head: { drive_file_id: "head-file-id" } }
    }
  };
  const bible = { characters: [{ character_id: "char_1", name: "A" }] };
  const row = { project_id: "project_1234567890123456", topic: "Old story", created_at: "2026-12-01T00:00:00.000Z" };
  const project = {
    owner_user_id: "12345",
    production: { character_bible: bible, character_assets: assets, scenes: [{ drive_file_id: "temporary-scene-file" }] },
    render: { variants: { "9:16": { drive_file_id: "temporary-video-file" } } },
    script: { text: "temporary script" },
    voice: { file_id: "temporary-audio-file" }
  };

  const cleaned = buildCleanedProjectSnapshot(row, project, "12345", "2026-12-10T00:00:00.000Z");
  assert.equal(cleaned.status, "cleanup_cancelled");
  assert.deepEqual(cleaned.production.character_bible, bible);
  assert.deepEqual(cleaned.production.character_assets, assets);
  assert.equal(cleaned.production.scenes, undefined);
  assert.equal(cleaned.render, undefined);
  assert.equal(cleaned.script, undefined);
  assert.equal(cleaned.voice, undefined);
  assert.equal(cleaned.cleanup.cancelled, true);
});

test("cleanup snapshot handles projects without reusable character assets", () => {
  const cleaned = buildCleanedProjectSnapshot(
    { project_id: "project_1234567890123456", topic: "No assets" },
    { production: { scenes: [{ image_prompt: "temporary" }] } },
    "12345",
    "2026-12-10T00:00:00.000Z"
  );
  assert.deepEqual(cleaned.production, {});
});
