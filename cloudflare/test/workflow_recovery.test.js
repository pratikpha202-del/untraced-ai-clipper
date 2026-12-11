import test from "node:test";
import assert from "node:assert/strict";
import { createOrInspectWorkflow } from "../src/workflow_recovery.js";

test("workflow recovery reports a newly created instance as queued", async () => {
  let created;
  const binding = {
    create: async (value) => { created = value; },
    get: async () => { throw new Error("must not inspect a new instance"); }
  };
  const result = await createOrInspectWorkflow(binding, "resume-1", { auto_image_resume: true });
  assert.equal(result.queued, true);
  assert.equal(result.created, true);
  assert.equal(created.id, "resume-1");
  assert.equal(created.params.update.auto_image_resume, true);
});

test("duplicate workflow is queued only when its existing instance is active", async () => {
  for (const status of ["queued", "running", "waiting", "waitingForPause"]) {
    const binding = {
      create: async () => { throw new Error("(instance.already_exists)"); },
      get: async (id) => ({ status: async () => ({ status }) })
    };
    const result = await createOrInspectWorkflow(binding, "resume-1", {});
    assert.equal(result.queued, true, status);
    assert.equal(result.existing, true, status);
  }
});

test("terminal duplicate workflow is not falsely reported as queued", async () => {
  const binding = {
    create: async () => { throw new Error("workflow already exists"); },
    get: async () => ({ status: async () => ({ status: "errored", error: { message: "provider failure" } }) })
  };
  const result = await createOrInspectWorkflow(binding, "resume-1", {});
  assert.equal(result.queued, false);
  assert.equal(result.status, "errored");
  assert.equal(result.error, "provider failure");
});

test("workflow recovery propagates non-duplicate creation errors", async () => {
  const binding = {
    create: async () => { throw new Error("binding unavailable"); },
    get: async () => { throw new Error("must not inspect"); }
  };
  await assert.rejects(() => createOrInspectWorkflow(binding, "resume-1", {}), /binding unavailable/);
});

test("workflow recovery reports status lookup failures instead of claiming success", async () => {
  const binding = {
    create: async () => { throw new Error("conflict"); },
    get: async () => { throw new Error("lookup unavailable"); }
  };
  const result = await createOrInspectWorkflow(binding, "resume-1", {});
  assert.equal(result.queued, false);
  assert.equal(result.status, "status_unavailable");
});
