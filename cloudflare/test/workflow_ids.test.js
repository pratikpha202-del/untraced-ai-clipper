import test from "node:test";
import assert from "node:assert/strict";
import { createProductionResumeWorkflowId } from "../src/workflow_ids.js";

test("resume workflow IDs stay short and use safe characters for long project IDs", () => {
  const projectId = "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6";
  const id = createProductionResumeWorkflowId("qc-render", projectId, "1234567890abcdef");
  assert.ok(id.length <= 80, id);
  assert.match(id, /^[A-Za-z0-9_-]+$/);
  assert.ok(id.startsWith("resume-qc-render-"));
});

test("resume workflow IDs are unique when a new nonce is supplied", () => {
  const first = createProductionResumeWorkflowId("scene", "project-123", "nonce-one");
  const second = createProductionResumeWorkflowId("scene", "project-123", "nonce-two");
  assert.notEqual(first, second);
});

test("resume workflow IDs reject missing project IDs or nonces", () => {
  assert.throws(() => createProductionResumeWorkflowId("scene", "", "nonce"));
  assert.throws(() => createProductionResumeWorkflowId("scene", "project", ""));
});
