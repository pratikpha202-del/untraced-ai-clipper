import test from "node:test";
import assert from "node:assert/strict";
import { normalizeRenderStageEvent, updateRenderPipelineStages } from "../src/render_stage_events.js";

test("normalizes only known render department stages and statuses", () => {
  assert.deepEqual(normalizeRenderStageEvent({
    event: "stage", stage: "animation_render", stage_status: "running", aspect: "9:16"
  }), {
    stage: "animation_render", status: "running", aspect: "9:16", runId: "",
    department: "animation", taskKey: "animation_render-9x16"
  });
  assert.equal(normalizeRenderStageEvent({ event: "stage", stage: "unknown", stage_status: "running" }), null);
  assert.equal(normalizeRenderStageEvent({ event: "stage", stage: "compositing", stage_status: "queued" }), null);
  assert.equal(normalizeRenderStageEvent({ event: "stage", stage: "final_qc", stage_status: "completed", aspect: "square" }), null);
});

test("ignores a late running callback after the same render run completed a stage", () => {
  const completed = normalizeRenderStageEvent({
    event: "stage", stage: "compositing", stage_status: "completed",
    aspect: "16:9", run_id: "run-42"
  });
  const running = normalizeRenderStageEvent({
    event: "stage", stage: "compositing", stage_status: "running",
    aspect: "16:9", run_id: "run-42"
  });
  const state = updateRenderPipelineStages({}, completed, "t2");
  assert.deepEqual(updateRenderPipelineStages(state, running, "t1"), state);
  const retry = normalizeRenderStageEvent({
    event: "stage", stage: "compositing", stage_status: "running",
    aspect: "16:9", run_id: "run-43"
  });
  assert.equal(updateRenderPipelineStages(state, retry, "t3")["16:9"].compositing.status, "running");
});

test("updates one aspect and stage without replacing other render department checkpoints", () => {
  const original = {
    "9:16": { animation_render: { status: "completed", updated_at: "t1" } },
    "16:9": { compositing: { status: "running", updated_at: "t2" } }
  };
  const event = normalizeRenderStageEvent({
    event: "stage", stage: "compositing", stage_status: "completed", aspect: "9:16"
  });
  const next = updateRenderPipelineStages(original, event, "t3");
  assert.deepEqual(next["9:16"], {
    animation_render: { status: "completed", updated_at: "t1" },
    compositing: { status: "completed", run_id: "", updated_at: "t3" }
  });
  assert.deepEqual(next["16:9"], original["16:9"]);
  assert.deepEqual(original["9:16"], { animation_render: { status: "completed", updated_at: "t1" } });
});
