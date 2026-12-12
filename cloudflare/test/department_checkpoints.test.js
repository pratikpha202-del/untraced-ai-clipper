import test from "node:test";
import assert from "node:assert/strict";
import { normalizeDepartmentCheckpoint } from "../src/department_checkpoints.js";

test("normalizes independent department checkpoint identity and payload", () => {
  assert.deepEqual(normalizeDepartmentCheckpoint({
    projectId: "project-123", scriptVersion: "script-v2", department: "Scene",
    taskKey: "scene-004", status: "ready", payload: { prompt: "A courtyard" }, attempt: 2
  }), {
    projectId: "project-123", scriptVersion: "script-v2", department: "scene",
    taskKey: "scene-004", status: "ready", payload: { prompt: "A courtyard" }, attempt: 2
  });
});

test("rejects missing identities, unknown departments and non-object payloads", () => {
  assert.throws(() => normalizeDepartmentCheckpoint({}), /projectId is required/);
  assert.throws(() => normalizeDepartmentCheckpoint({
    projectId: "p", scriptVersion: "v1", department: "unknown", taskKey: "t"
  }), /Unknown production department/);
  assert.throws(() => normalizeDepartmentCheckpoint({
    projectId: "p", scriptVersion: "v1", department: "scene", taskKey: "t", payload: []
  }), /payload must be a JSON object/);
});

test("script version is part of the checkpoint identity so old script outputs cannot be reused", () => {
  const oldVersion = normalizeDepartmentCheckpoint({
    projectId: "p", scriptVersion: "v1", department: "scene", taskKey: "scene-1"
  });
  const newVersion = normalizeDepartmentCheckpoint({
    projectId: "p", scriptVersion: "v2", department: "scene", taskKey: "scene-1"
  });
  assert.notEqual(oldVersion.scriptVersion, newVersion.scriptVersion);
  assert.equal(oldVersion.taskKey, newVersion.taskKey);
});
