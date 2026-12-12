import test from "node:test";
import assert from "node:assert/strict";
import { shouldBlockBackgroundOnlyRigGeneration } from "../src/telegram.js";

test("background-only project without linked rig packs blocks rig generation", () => {
  const project = { production: { image_generation_mode: "background_only", character_bible: { characters: [{ id: "student", name: "Student" }] }, character_assets: {} } };
  assert.equal(shouldBlockBackgroundOnlyRigGeneration(project, false), true);
});

test("background-only project with existing complete project rig packs does not block", () => {
  const parts = Object.fromEntries(Array.from({ length: 16 }, (_, i) => ["part" + i, { drive_file_id: "drive-file-" + i }]));
  const project = { production: {
    image_generation_mode: "background_only",
    character_bible: { characters: [{ id: "student", name: "Student" }] },
    character_assets: { student: { reference: { drive_file_id: "reference-file" }, manifest: { drive_file_id: "manifest-file" }, rig_parts: parts } }
  } };
  assert.equal(shouldBlockBackgroundOnlyRigGeneration(project, false), false);
});

test("non-background-only project keeps the normal rig-generation path", () => {
  const project = { production: { image_generation_mode: "full_scene", character_bible: { characters: [{ id: "student", name: "Student" }] }, character_assets: {} } };
  assert.equal(shouldBlockBackgroundOnlyRigGeneration(project, false), false);
});

test("already linked animation assets are accepted in background-only mode", () => {
  const project = { production: { image_generation_mode: "background_only", character_assets: {} } };
  assert.equal(shouldBlockBackgroundOnlyRigGeneration(project, true), false);
});
