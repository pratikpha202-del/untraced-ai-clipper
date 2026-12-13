import test from "node:test";
import assert from "node:assert/strict";
import { resolveSceneImageReferencePolicy } from "../src/scene_image_reference_policy.js";

test("keeps reference-guided generation for scenes with up to four locked characters", () => {
  assert.deepEqual(resolveSceneImageReferencePolicy({ characterCount: 4 }), {
    backgroundOnly: false, reason: "reference_guided", useCharacterReferences: true
  });
});

test("uses a background plate for scenes with more than four locked characters", () => {
  assert.deepEqual(resolveSceneImageReferencePolicy({ characterCount: 5 }), {
    backgroundOnly: true, reason: "large_cast_background_plate", useCharacterReferences: false
  });
});

test("respects the project's explicit background-only mode", () => {
  assert.deepEqual(resolveSceneImageReferencePolicy({ backgroundOnly: true, characterCount: 2 }), {
    backgroundOnly: true, reason: "configured_background_only", useCharacterReferences: false
  });
});

test("rejects invalid character counts", () => {
  assert.throws(() => resolveSceneImageReferencePolicy({ characterCount: -1 }), /non-negative integer/);
  assert.throws(() => resolveSceneImageReferencePolicy({ characterCount: 1.5 }), /non-negative integer/);
});
