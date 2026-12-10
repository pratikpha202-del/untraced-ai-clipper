import test from "node:test";
import assert from "node:assert/strict";
import {
  acquireProductionWorkflowLock,
  acquireProductionWorkflowLockWithRetry,
  heartbeatProductionWorkflowLock,
  releaseProductionWorkflowLock
} from "../src/production_lock.js";

function fakeDb() {
  const rows = new Map();
  const projects = new Map([["p1", { status: "production" }], ["cancelled", { status: "cancelled" }]]);
  return {
    rows,
    projects,
    prepare(sql) {
      return {
        values: [],
        bind(...values) { this.values = values; return this; },
        async run() {
          const v = this.values;
          if (sql.includes("INSERT INTO production_workflow_locks")) {
            const [projectId, ownerId, stage, expiresAt, updatedAt] = v;
            const current = rows.get(projectId);
            if (!current || current.lease_expires_at <= updatedAt || current.owner_id === ownerId) {
              rows.set(projectId, { owner_id: ownerId, active_stage: stage, lease_expires_at: expiresAt, updated_at: updatedAt });
              return { meta: { changes: 1 } };
            }
            return { meta: { changes: 0 } };
          }
          if (sql.startsWith("UPDATE production_workflow_locks")) {
            const [stage, expiresAt, updatedAt, projectId, ownerId] = v;
            const current = rows.get(projectId);
            if (current?.owner_id === ownerId) {
              rows.set(projectId, { ...current, active_stage: stage, lease_expires_at: expiresAt, updated_at: updatedAt });
              return { meta: { changes: 1 } };
            }
            return { meta: { changes: 0 } };
          }
          if (sql.startsWith("DELETE FROM production_workflow_locks")) {
            const [projectId, ownerId] = v;
            const current = rows.get(projectId);
            if (current?.owner_id === ownerId) {
              rows.delete(projectId);
              return { meta: { changes: 1 } };
            }
            return { meta: { changes: 0 } };
          }
          throw new Error("Unexpected SQL: " + sql);
        },
        async first() {
          const [projectId] = this.values;
          if (sql.includes("SELECT status FROM projects")) return projects.get(projectId) || null;
          const current = rows.get(projectId);
          return current ? { owner_id: current.owner_id } : null;
        }
      };
    }
  };
}

test("only one workflow can own a project lock at a time", async () => {
  const db = fakeDb();
  assert.equal(await acquireProductionWorkflowLock(db, "p1", "workflow-a", "scene", 1000, 10000), true);
  assert.equal(await acquireProductionWorkflowLock(db, "p1", "workflow-b", "images", 2000, 10000), false);
  assert.equal(db.rows.get("p1").owner_id, "workflow-a");
});

test("the same workflow can reacquire and heartbeat its lease", async () => {
  const db = fakeDb();
  assert.equal(await acquireProductionWorkflowLock(db, "p1", "workflow-a", "scene", 1000, 10000), true);
  assert.equal(await acquireProductionWorkflowLock(db, "p1", "workflow-a", "scene", 2000, 10000), true);
  assert.equal(await heartbeatProductionWorkflowLock(db, "p1", "workflow-a", "scene-18", 3000, 10000), true);
  assert.equal(db.rows.get("p1").active_stage, "scene-18");
  assert.equal(db.rows.get("p1").lease_expires_at, new Date(13000).toISOString());
});

test("an expired lease can be claimed by a recovery workflow", async () => {
  const db = fakeDb();
  assert.equal(await acquireProductionWorkflowLock(db, "p1", "workflow-a", "scene", 1000, 1000), true);
  assert.equal(await acquireProductionWorkflowLock(db, "p1", "workflow-b", "scene-recovery", 2500, 1000), true);
  assert.equal(db.rows.get("p1").owner_id, "workflow-b");
});

test("a workflow cannot heartbeat or release another workflow's lock", async () => {
  const db = fakeDb();
  await acquireProductionWorkflowLock(db, "p1", "workflow-a", "scene", 1000, 10000);
  assert.equal(await heartbeatProductionWorkflowLock(db, "p1", "workflow-b", "images", 2000, 10000), false);
  assert.equal(await releaseProductionWorkflowLock(db, "p1", "workflow-b"), false);
  assert.equal(db.rows.get("p1").owner_id, "workflow-a");
  assert.equal(await releaseProductionWorkflowLock(db, "p1", "workflow-a"), true);
  assert.equal(db.rows.has("p1"), false);
});

test("a queued continuation retries briefly while the previous workflow releases its lock", async () => {
  const db = fakeDb();
  await acquireProductionWorkflowLock(db, "p1", "workflow-a", "images", 1000, 10000);
  let waits = 0;
  const acquired = await acquireProductionWorkflowLockWithRetry(
    db, "p1", "workflow-b", "images",
    {
      attempts: 4,
      now: () => 2000 + waits * 2000,
      wait: async () => {
        waits += 1;
        if (waits === 1) await releaseProductionWorkflowLock(db, "p1", "workflow-a");
      }
    }
  );
  assert.equal(acquired, true);
  assert.equal(waits, 1);
  assert.equal(db.rows.get("p1").owner_id, "workflow-b");
});

test("lock retry stops after the configured bounded attempts", async () => {
  const db = fakeDb();
  await acquireProductionWorkflowLock(db, "p1", "workflow-a", "images", 1000, 10000);
  let waits = 0;
  const acquired = await acquireProductionWorkflowLockWithRetry(
    db, "p1", "workflow-b", "images",
    { attempts: 3, now: () => 2000, wait: async () => { waits += 1; } }
  );
  assert.equal(acquired, false);
  assert.equal(waits, 2);
  assert.equal(db.rows.get("p1").owner_id, "workflow-a");
});

test("a user-cancelled project cannot acquire or heartbeat a production lock", async () => {
  const db = fakeDb();
  assert.equal(await acquireProductionWorkflowLock(db, "cancelled", "workflow-a", "scene", 1000, 10000), false);
  db.rows.set("cancelled", { owner_id: "workflow-a", active_stage: "scene", lease_expires_at: new Date(11000).toISOString(), updated_at: new Date(1000).toISOString() });
  assert.equal(await heartbeatProductionWorkflowLock(db, "cancelled", "workflow-a", "scene", 2000, 10000), false);
});
