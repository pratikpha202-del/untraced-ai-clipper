import test from "node:test";
import assert from "node:assert/strict";
import { createOrInspectWorkflow, inspectAndReleaseTerminalWorkflowLock } from "../src/workflow_recovery.js";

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


function lockDb(lock, deleteChanges = 1) {
  let deleted = false;
  return {
    prepare(sql) {
      return {
        bind(...args) {
          return {
            first: async () => {
              if (sql.includes("SELECT owner_id, lease_expires_at")) {
                return deleted ? null : lock;
              }
              return null;
            },
            run: async () => {
              deleted = true;
              return { meta: { changes: deleteChanges } };
            }
          };
        }
      };
    }
  };
}

test("image recovery keeps a lock owned by an active workflow", async () => {
  const db = lockDb({ owner_id: "wf-active", lease_expires_at: new Date(Date.now() + 60000).toISOString() });
  const binding = { get: async () => ({ status: async () => ({ status: "running" }) }) };
  const result = await inspectAndReleaseTerminalWorkflowLock(db, binding, "project-1");
  assert.equal(result.recover, false);
  assert.equal(result.reason, "owner_active");
});

test("image recovery releases a live lease only after its workflow is terminal", async () => {
  const db = lockDb({ owner_id: "wf-done", lease_expires_at: new Date(Date.now() + 60000).toISOString() });
  const binding = { get: async () => ({ status: async () => ({ status: "errored" }) }) };
  const result = await inspectAndReleaseTerminalWorkflowLock(db, binding, "project-1");
  assert.equal(result.recover, true);
  assert.equal(result.reason, "terminal_owner_lock_released");
  assert.equal(result.status, "errored");
});

test("image recovery does not clear a lock when owner status cannot be inspected", async () => {
  const db = lockDb({ owner_id: "wf-unknown", lease_expires_at: new Date(Date.now() + 60000).toISOString() });
  const binding = { get: async () => { throw new Error("instance lookup unavailable"); } };
  const result = await inspectAndReleaseTerminalWorkflowLock(db, binding, "project-1");
  assert.equal(result.recover, false);
  assert.equal(result.reason, "owner_status_unavailable");
});

test("image recovery allows retry after an expired lock lease", async () => {
  const db = lockDb({ owner_id: "wf-old", lease_expires_at: new Date(Date.now() - 1000).toISOString() });
  const binding = { get: async () => { throw new Error("must not inspect expired lock"); } };
  const result = await inspectAndReleaseTerminalWorkflowLock(db, binding, "project-1");
  assert.equal(result.recover, true);
  assert.equal(result.reason, "expired_lock");
});


test("image recovery preserves paused and unknown workflow states", async () => {
  for (const status of ["paused", "sleeping", "unknown", "waitingForEvent"]) {
    const db = lockDb({ owner_id: "wf-" + status, lease_expires_at: new Date(Date.now() + 60000).toISOString() });
    const binding = { get: async () => ({ status: async () => ({ status }) }) };
    const result = await inspectAndReleaseTerminalWorkflowLock(db, binding, "project-1");
    assert.equal(result.recover, false, status);
    assert.equal(result.reason, status === "paused" || status === "sleeping" ? "owner_active" : "owner_status_not_terminal", status);
  }
});

test("image recovery releases only explicitly terminal workflow states", async () => {
  for (const status of ["complete", "completed", "errored", "failed", "terminated", "cancelled", "canceled"]) {
    const db = lockDb({ owner_id: "wf-" + status, lease_expires_at: new Date(Date.now() + 60000).toISOString() });
    const binding = { get: async () => ({ status: async () => ({ status }) }) };
    const result = await inspectAndReleaseTerminalWorkflowLock(db, binding, "project-1");
    assert.equal(result.recover, true, status);
    assert.equal(result.reason, "terminal_owner_lock_released", status);
  }
});
