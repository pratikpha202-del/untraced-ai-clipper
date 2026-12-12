import test from "node:test";
import assert from "node:assert/strict";
import { canReviewScript, resetDerivedProductionForScript } from "../src/telegram.js";

test("script rejection eligibility is limited to the current pending script", () => {
  assert.equal(canReviewScript({ status: "script_awaiting_approval", script: { status: "awaiting_approval" } }), true);
  assert.equal(canReviewScript({ status: "script_approved", script: { status: "approved" } }), false);
  assert.equal(canReviewScript({ status: "cancelled", script: { status: "rejected" } }), false);
  assert.equal(canReviewScript({ status: "script_awaiting_approval", script: { status: "rejected" } }), false);
});

test("regenerating a script replaces narration and invalidates every downstream artifact", () => {
  const project = {
    files: { "scripts/narration.txt": "old script", "audio/old.wav": "old-audio" },
    production: { scenes: [{ scene: 1, image_prompt: "old" }], character_bible: { characters: [{ id: "old" }] } },
    voice: { file_id: "old-voice" },
    flow: { file_id: "old-flow" },
    images: { qc: { status: "passed" } },
    render: { status: "approved" },
    metadata: { status: "approved" }
  };
  resetDerivedProductionForScript(project, "new replacement script");
  assert.deepEqual(project.files, { "scripts/narration.txt": "new replacement script" });
  assert.deepEqual(project.production, {});
  assert.equal(project.voice, null);
  assert.equal(project.flow, null);
  assert.deepEqual(project.images, {});
  assert.equal(project.render, null);
  assert.equal(project.metadata, null);
});
