import test from "node:test";
import assert from "node:assert/strict";
import { classifyProductionError, canAutoRepairStage, classifyImageStageResult, shouldSkipRenderDispatch, isEligibleForAutoRenderRecovery } from "../src/production_supervisor.js";

test("classifies temporary provider failures as recoverable", () => {
  const result = classifyProductionError(new Error("Gemini HTTP 503 service unavailable"));
  assert.equal(result.category, "transient_provider");
  assert.equal(result.recoverable, true);
  assert.equal(canAutoRepairStage("Character and scene preparation", result), true);
});

test("classifies malformed provider JSON for checkpoint-safe regeneration", () => {
  const result = classifyProductionError(new Error("AI returned malformed character bible JSON."));
  assert.equal(result.category, "invalid_provider_output");
  assert.equal(canAutoRepairStage("Character and scene preparation", result), true);
});

test("waits for rate limits and quota cooldown before checkpoint-safe recovery", () => {
  const result = classifyProductionError(new Error("429 rate limit exceeded"));
  assert.equal(result.category, "rate_limited");
  assert.equal(result.recoverable, true);
  assert.equal(result.action, "wait_for_provider_cooldown");
  assert.equal(canAutoRepairStage("Character and scene preparation", result), true);
});

test("allows the Master Supervisor to safely retry rate-limited narration generation", () => {
  const result = classifyProductionError(new Error("Too Many Requests: retry after 48"));
  assert.equal(result.category, "rate_limited");
  assert.equal(canAutoRepairStage("Narration audio generation (Narration Agent)", result), true);
  assert.equal(canAutoRepairStage("AI scene image generation", result), false);
});

test("does not auto-retry credentials, permissions, or unknown failures", () => {
  const denied = classifyProductionError(new Error("Google API key is not configured"));
  const unknown = classifyProductionError(new Error("Project schema is inconsistent"));
  assert.equal(canAutoRepairStage("Character and scene preparation", denied), false);
  assert.equal(canAutoRepairStage("Character and scene preparation", unknown), false);
});

test("never repeats image generation or render stages automatically through this repair path", () => {
  const transient = classifyProductionError(new Error("fetch failed: connection reset"));
  assert.equal(canAutoRepairStage("AI scene image generation", transient), false);
  assert.equal(canAutoRepairStage("Cloud video rendering", transient), false);
});


test("recognizes HTTP 429 text with optional whitespace", () => {
  for (const message of ["HTTP 429", "HTTP429", "provider returned http   429"]) {
    const result = classifyProductionError(new Error(message));
    assert.equal(result.category, "rate_limited", message);
  }
});


test("classifies HTTP 524 vision gateway timeouts as transient provider failures", () => {
  const result = classifyProductionError(new Error("Image QC vision request failed (HTTP 524): provider error"));
  assert.equal(result.category, "transient_provider");
  assert.equal(result.recoverable, true);
  assert.equal(result.action, "bounded_retry");
});

test("classifies Cloudflare subrequest exhaustion as a durable-step sizing issue, not a provider outage", () => {
  const result = classifyProductionError(new Error("Too many subrequests by single Worker invocation."));
  assert.equal(result.category, "worker_subrequest_limit");
  assert.equal(result.recoverable, true);
  assert.equal(result.action, "split_into_durable_attempts");
  assert.equal(canAutoRepairStage("Scene prompt generation (Scene Agent)", result), true);
  assert.equal(canAutoRepairStage("AI scene image generation", result), false);
  assert.equal(canAutoRepairStage("Cloud video rendering", result), false);
});


test("classifies Groq failed_generation JSON rejection as a safe Scene Agent repair", () => {
  const result = classifyProductionError(new Error('Groq HTTP 400 | failed_generation: json_validate_failed'));
  assert.equal(result.category, "invalid_provider_output");
  assert.equal(result.recoverable, true);
  assert.equal(canAutoRepairStage("Scene prompt generation (Scene Agent)", result), true);
});


test("image supervisor accepts only a completed image checkpoint as render-ready", () => {
  assert.deepEqual(classifyImageStageResult({
    status: "images_ready", generated: 31, total: 31
  }), { state: "ready" });
  assert.deepEqual(classifyImageStageResult({
    status: "ready", skipped: true, project_status: "images_ready"
  }), { state: "ready" });
});

test("image supervisor treats a queued continuation as waiting, not render-ready", () => {
  assert.deepEqual(classifyImageStageResult({
    status: "images_generating", generated: 1, total: 31, queued: true
  }), { state: "queued" });
});

test("image supervisor blocks rendering when the next image workflow was not queued", () => {
  assert.deepEqual(classifyImageStageResult({
    status: "images_generating", generated: 0, total: 31, queued: false
  }), {
    state: "blocked", reason: "Image continuation could not be queued.",
    generated: 0, total: 31, status: "images_generating"
  });
});

test("image supervisor blocks rendering while external Flow images are missing", () => {
  assert.equal(classifyImageStageResult({
    status: "awaiting_flow_images", generated: 0, total: 31
  }).state, "blocked");
});


test("render supervisor skips only genuinely queued, running, completed, or video-approved projects", () => {
  assert.equal(shouldSkipRenderDispatch({ status: "awaiting_video_approval", render: { status: "queued" } }), true);
  assert.equal(shouldSkipRenderDispatch({ status: "awaiting_video_approval", render: { status: "running" } }), true);
  assert.equal(shouldSkipRenderDispatch({ status: "awaiting_video_approval", render: { status: "completed" } }), true);
  assert.equal(shouldSkipRenderDispatch({ status: "video_approved", render: { status: "failed" } }), true);
  assert.equal(shouldSkipRenderDispatch({ status: "awaiting_video_approval", render: { status: "failed" } }), false);
  assert.equal(shouldSkipRenderDispatch({ status: "awaiting_video_approval", render: {} }), false);
});


test("Master Manager may reopen only a stale unqueued awaiting-video project", () => {
  const update = { auto_render_recovery: true };
  assert.equal(isEligibleForAutoRenderRecovery({ status: "awaiting_video_approval", render: {} }, update), true);
  assert.equal(isEligibleForAutoRenderRecovery({ status: "awaiting_video_approval", render: { status: "failed" } }, update), true);
  assert.equal(isEligibleForAutoRenderRecovery({ status: "awaiting_video_approval", render: { status: "blocked" } }, update), true);
  for (const status of ["queued", "running", "completed", "delivered_for_approval"]) {
    assert.equal(isEligibleForAutoRenderRecovery({ status: "awaiting_video_approval", render: { status } }, update), false, status);
  }
  assert.equal(isEligibleForAutoRenderRecovery({ status: "awaiting_video_approval", render: {} }, {}), false);
  assert.equal(isEligibleForAutoRenderRecovery({ status: "images_ready", render: {} }, update), false);
});
