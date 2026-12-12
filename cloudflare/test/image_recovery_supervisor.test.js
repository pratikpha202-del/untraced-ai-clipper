import test from "node:test";
import assert from "node:assert/strict";
import { classifyImageRecoveryStatus } from "../src/image_recovery_supervisor.js";

test("stale generating images are eligible for lock inspection and recovery", () => {
  assert.deepEqual(classifyImageRecoveryStatus("generating", "2026-12-12T10:00:00.000Z", "2026-12-13T10:00:00.000Z"), {
    eligible: true, decision: "checking_workflow_lock", reason: "stale_generation_checkpoint"
  });
});

test("Flow-only projects wait for manual assets and are never auto-retried", () => {
  assert.deepEqual(classifyImageRecoveryStatus("awaiting_flow_images", "2026-12-12T10:00:00.000Z", "2026-12-13T10:00:00.000Z"), {
    eligible: false, decision: "waiting_for_manual_flow_assets", reason: "flow_assets_required"
  });
});

test("daily quota pauses wait until the next UTC date", () => {
  assert.equal(classifyImageRecoveryStatus("paused_daily_free_limit", "2026-12-13T02:00:00.000Z", "2026-12-13T08:00:00.000Z").eligible, false);
  assert.equal(classifyImageRecoveryStatus("paused_daily_neuron_limit", "2026-12-12T23:59:00.000Z", "2026-12-13T00:01:00.000Z").eligible, true);
});

test("missing and unknown image states fail closed instead of looping retries", () => {
  assert.equal(classifyImageRecoveryStatus("", "2026-12-12T00:00:00.000Z", "2026-12-13T00:00:00.000Z").reason, "image_status_missing");
  assert.equal(classifyImageRecoveryStatus("pending_stylization_retry", "2026-12-12T00:00:00.000Z", "2026-12-13T00:00:00.000Z").decision, "blocked_unsupported_image_state");
});
