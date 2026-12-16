import test from "node:test";
import assert from "node:assert/strict";
import { claimScenePrompt, completeScenePromptClaim, releaseScenePromptClaim } from "../src/production.js";

function mockClaimsDb() {
  const rows = new Map();
  return {
    rows,
    prepare(sql) {
      return {
        bind(...values) {
          return {
            async run() {
              if (sql.includes("INSERT INTO scene_prompt_claims")) {
                const [projectId, sceneNumber, token, lease, updated, now] = values;
                const key = projectId + ":" + sceneNumber;
                const current = rows.get(key);
                if (!current) rows.set(key, { claim_token: token, status: "claimed", lease_expires_at: lease, updated_at: updated });
                else if (current.status !== "completed" && (current.claim_token === token || !Number.isFinite(Date.parse(current.lease_expires_at || "")) || Date.parse(current.lease_expires_at) <= Date.parse(now))) {
                  rows.set(key, { claim_token: token, status: "claimed", lease_expires_at: lease, updated_at: updated });
                }
                return { meta: { changes: 1 } };
              }
              if (sql.includes("SET status = 'completed'")) {
                const [updated, projectId, sceneNumber, token] = values;
                const key = projectId + ":" + sceneNumber;
                const current = rows.get(key);
                if (current?.claim_token === token) rows.set(key, { ...current, status: "completed", updated_at: updated });
                return { meta: { changes: current?.claim_token === token ? 1 : 0 } };
              }
              if (sql.includes("SET status = 'pending'")) {
                const [updated, projectId, sceneNumber, token] = values;
                const key = projectId + ":" + sceneNumber;
                const current = rows.get(key);
                if (current?.claim_token === token && current.status === "claimed") rows.set(key, { ...current, status: "pending", lease_expires_at: "1970-01-01T00:00:00.000Z", updated_at: updated });
                return { meta: { changes: 1 } };
              }
              throw new Error("Unexpected SQL: " + sql);
            },
            async first() {
              const [projectId, sceneNumber] = values;
              return rows.get(projectId + ":" + sceneNumber) || null;
            }
          };
        }
      };
    }
  };
}

test("atomic scene claims allow only one concurrent worker for a project scene", async () => {
  const db = mockClaimsDb();
  const results = await Promise.all([
    claimScenePrompt(db, "project-1234567890123456", 4, "worker-a"),
    claimScenePrompt(db, "project-1234567890123456", 4, "worker-b")
  ]);
  assert.equal(results.filter(Boolean).length, 1);
  assert.equal(db.rows.size, 1);
});

test("completed scene claims cannot be reclaimed by another worker", async () => {
  const db = mockClaimsDb();
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 2, "worker-a"), true);
  assert.equal(await completeScenePromptClaim(db, "project-1234567890123456", 2, "worker-a"), true);
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 2, "worker-b"), false);
});

test("expired scene prompt claims can be safely reclaimed after the worker lease", async () => {
  const db = mockClaimsDb();
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 5, "worker-a"), true);
  const row = db.rows.get("project-1234567890123456:5");
  db.rows.set("project-1234567890123456:5", {
    ...row,
    lease_expires_at: "1970-01-01T00:00:00.000Z"
  });
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 5, "worker-b"), true);
  assert.equal(db.rows.get("project-1234567890123456:5").claim_token, "worker-b");
});

test("failed scene claims can be released and safely retried", async () => {
  const db = mockClaimsDb();
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 3, "worker-a"), true);
  await releaseScenePromptClaim(db, "project-1234567890123456", 3, "worker-a");
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 3, "worker-b"), true);
});


test("claimed scene rows with missing or malformed lease timestamps are recoverable", async () => {
  const db = mockClaimsDb();
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 6, "worker-a"), true);
  const key = "project-1234567890123456:6";
  const row = db.rows.get(key);
  db.rows.set(key, { ...row, lease_expires_at: null });
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 6, "worker-b"), true);
  assert.equal(db.rows.get(key).claim_token, "worker-b");
  db.rows.set(key, { ...db.rows.get(key), lease_expires_at: "not-a-date" });
  assert.equal(await claimScenePrompt(db, "project-1234567890123456", 6, "worker-c"), true);
  assert.equal(db.rows.get(key).claim_token, "worker-c");
});
