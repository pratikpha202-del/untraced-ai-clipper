import test from "node:test";
import assert from "node:assert/strict";
import { canReviewScript, cancelProjectForScriptRejection, resetDerivedProductionForScript } from "../src/telegram.js";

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

test("rejecting a pending script immediately cancels its project and prevents production", () => {
  const project = {
    status: "script_awaiting_approval",
    script: { status: "awaiting_approval" },
    production: { status: "generating" },
    series: { enabled: true, status: "part_1_script_ready" },
    trend_radar: { production_queued: true }
  };
  cancelProjectForScriptRejection(project, "123", "2026-12-12T18:00:00.000Z");
  assert.equal(project.status, "cancelled");
  assert.equal(project.script.status, "rejected");
  assert.equal(project.cancelled_by, "123");
  assert.equal(project.cancellation_reason, "script_rejected");
  assert.equal(project.production.status, "cancelled");
  assert.equal(project.series.status, "cancelled");
  assert.equal(project.trend_radar.production_queued, false);
  assert.equal(canReviewScript(project), false);
});
