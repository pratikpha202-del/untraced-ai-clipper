import test from "node:test";
import assert from "node:assert/strict";
import {
  upsertStudioProject, enqueueStudioJob, claimNextStudioJob, heartbeatStudioJob,
  finishStudioJob, requestProjectJobsCancellation, listStudioProjectJobs, startStudioJob, finishCurrentStudioProjectJob
} from "../src/studio_jobs.js";

function fakeDb() {
  const state = { projects: new Map(), jobs: new Map(), events: new Map() };
  const result = (count) => ({ success: true, meta: { changes: count } });
  return {
    state,
    prepare(sql) {
      return {
        bind(...args) {
          return {
            async run() {
              if (sql.startsWith("INSERT INTO studio_projects")) {
                const [id, owner, type, table, status, stage, progress, currentJob, error, created, updated] = args;
                const old = state.projects.get(id);
                if (!old) {
                  state.projects.set(id, { project_id:id, owner_user_id:owner, studio_type:type, source_table:table,
                    status, stage, progress_percent:progress, current_job_id:currentJob, last_error:error,
                    created_at:created, updated_at:updated });
                  return result(1);
                }
                if (old.owner_user_id !== owner || old.studio_type !== type || old.source_table !== table) return result(0);
                Object.assign(old, { status, stage, progress_percent:progress,
                  current_job_id: currentJob || old.current_job_id, last_error:error, updated_at:updated });
                return result(1);
              }
              if (sql.startsWith("INSERT OR IGNORE INTO studio_jobs")) {
                const [id, projectId, owner, type, stage, key, payload, maxAttempts, created, updated] = args;
                if ([...state.jobs.values()].some((j) => j.idempotency_key === key)) return result(0);
                state.jobs.set(id, { job_id:id, project_id:projectId, owner_user_id:owner, studio_type:type,
                  stage, status:"queued", idempotency_key:key, payload_json:payload, result_json:"{}",
                  attempt_count:0, max_attempts:maxAttempts, lease_owner:null, lease_expires_at:null,
                  heartbeat_at:null, cancel_requested_at:null, created_at:created, updated_at:updated });
                return result(1);
              }
              if (sql.startsWith("UPDATE studio_projects SET current_job_id = ?")) {
                const [jobId, updated, projectId, owner] = args;
                const p = state.projects.get(projectId);
                if (p && p.owner_user_id === owner) { p.current_job_id = jobId; p.updated_at = updated; return result(1); }
                return result(0);
              }
              if (sql.startsWith("INSERT OR IGNORE INTO studio_project_events")) {
                const [id, projectId, jobId, type, stage, status, message, payload, created] = args;
                if (state.events.has(id)) return result(0);
                state.events.set(id, { event_id:id, project_id:projectId, job_id:jobId, event_type:type,
                  stage, status, message, payload_json:payload, created_at:created });
                return result(1);
              }
              if (sql.startsWith("UPDATE studio_jobs SET status = 'failed'")) return result(0);
              if (sql.startsWith("UPDATE studio_jobs SET status = ?, result_json")) {
                const [status, resultJson, errorCode, errorMessage, updated, id, worker] = args;
                const j = state.jobs.get(id);
                if (!j || j.lease_owner !== worker || !["running","cancel_requested"].includes(j.status)) return result(0);
                j.status = j.status === "cancel_requested" ? "cancelled" : status;
                j.result_json = resultJson; j.error_code = errorCode; j.error_message = errorMessage;
                j.lease_expires_at = null; j.updated_at = updated; return result(1);
              }
              if (sql.startsWith("UPDATE studio_projects SET current_job_id = NULL")) {
                const [error, updated, projectId, jobId] = args;
                const p = state.projects.get(projectId);
                if (p && p.current_job_id === jobId) { p.current_job_id = null; p.last_error = error; p.updated_at = updated; return result(1); }
                return result(0);
              }
              if (sql.startsWith("UPDATE studio_jobs SET heartbeat_at")) {
                const [heartbeat, expiry, updated, id, worker] = args;
                const j = state.jobs.get(id);
                if (!j || j.lease_owner !== worker || j.status !== "running") return result(0);
                j.heartbeat_at = heartbeat; j.lease_expires_at = expiry; j.updated_at = updated; return result(1);
              }
              if (sql.startsWith("UPDATE studio_jobs SET status = 'cancelled'")) {
                const [requested, updated, projectId, owner] = args; let count = 0;
                for (const j of state.jobs.values()) if (j.project_id === projectId && j.owner_user_id === owner && j.status === "queued") {
                  j.status = "cancelled"; j.cancel_requested_at = requested; j.lease_expires_at = null; j.updated_at = updated; count++;
                }
                return result(count);
              }
              if (sql.startsWith("UPDATE studio_jobs SET status = 'cancel_requested'")) {
                const [requested, updated, projectId, owner] = args; let count = 0;
                for (const j of state.jobs.values()) if (j.project_id === projectId && j.owner_user_id === owner && j.status === "running") {
                  j.status = "cancel_requested"; j.cancel_requested_at = requested; j.updated_at = updated; count++;
                }
                return result(count);
              }
              return result(0);
            },
            async first() {
              if (sql.startsWith("SELECT * FROM studio_jobs WHERE idempotency_key")) {
                const matches = [...state.jobs.values()].filter((j) =>
                  j.idempotency_key === args[0] ||
                  (sql.includes("OR idempotency_key LIKE") && j.idempotency_key.startsWith(args[0] + ":retry:"))
                );
                return sql.includes("OR idempotency_key LIKE") ? (matches[matches.length - 1] || null)
                  : (matches[0] || null);
              }
              if (sql.startsWith("SELECT j.job_id, j.lease_owner FROM studio_projects p JOIN studio_jobs j")) {
                const p = state.projects.get(args[0]);
                const j = p && state.jobs.get(p.current_job_id);
                return p && p.owner_user_id === args[1] && j
                  ? { job_id: j.job_id, lease_owner: j.lease_owner } : null;
              }
              if (sql.startsWith("SELECT project_id, owner_user_id, stage, status FROM studio_jobs")) {
                const j = state.jobs.get(args[0]);
                return j && j.lease_owner === args[1]
                  ? { project_id:j.project_id, owner_user_id:j.owner_user_id, stage:j.stage, status:j.status } : null;
              }
              if (sql.startsWith("UPDATE studio_jobs") && sql.includes("WHERE job_id = ? AND status = 'queued'") && sql.includes("RETURNING *")) {
                const [worker, leaseUntil, heartbeat, updated, id] = args;
                const job = state.jobs.get(id);
                if (!job || job.status !== "queued") return null;
                job.status = "running"; job.lease_owner = worker; job.lease_expires_at = leaseUntil;
                job.heartbeat_at = heartbeat; job.attempt_count++; job.updated_at = updated;
                return { ...job };
              }
              if (sql.startsWith("UPDATE studio_jobs") && sql.includes("RETURNING *")) {
                const [worker, leaseUntil, heartbeat, updated, now1, now2] = args;
                const job = [...state.jobs.values()].filter((j) => j.attempt_count < j.max_attempts &&
                  (j.status === "queued" || (j.status === "running" && j.lease_expires_at && j.lease_expires_at <= now1)))
                  .sort((a,b) => a.created_at.localeCompare(b.created_at))[0];
                if (!job) return null;
                job.status = "running"; job.lease_owner = worker; job.lease_expires_at = leaseUntil;
                job.heartbeat_at = heartbeat; job.attempt_count++; job.updated_at = updated;
                return { ...job };
              }
              return null;
            },
            async all() {
              if (sql.startsWith("SELECT * FROM studio_jobs")) {
                return { results: [...state.jobs.values()].filter((j) => j.project_id === args[0] && j.owner_user_id === args[1]) };
              }
              return { results: [] };
            }
          };
        }
      };
    }
  };
}

test("Studio registry validates project type and preserves the active job pointer", async () => {
  const db = fakeDb();
  await upsertStudioProject(db, { projectId:"story-1", ownerUserId:"u1", studioType:"story",
    sourceTable:"projects", status:"images_ready", stage:"render", createdAt:"2026-12-15T00:00:00Z" });
  db.state.projects.get("story-1").current_job_id = "job-existing";
  await upsertStudioProject(db, { projectId:"story-1", ownerUserId:"u1", studioType:"story",
    sourceTable:"projects", status:"rendering", stage:"render", createdAt:"2026-12-15T00:00:00Z" });
  assert.equal(db.state.projects.get("story-1").current_job_id, "job-existing");
  await assert.rejects(() => upsertStudioProject(db, { projectId:"x", ownerUserId:"u1",
    studioType:"other", sourceTable:"projects" }), /Unsupported Studio type/);
});

test("job enqueue is idempotent for the same project stage and revision", async () => {
  const db = fakeDb();
  await upsertStudioProject(db, { projectId:"story-1", ownerUserId:"u1", studioType:"story", sourceTable:"projects", status:"images_ready" });
  const input = { projectId:"story-1", ownerUserId:"u1", studioType:"story", stage:"render",
    idempotencyKey:"story-1:render:r1", payload:{ revision:1 } };
  const first = await enqueueStudioJob(db, input);
  const second = await enqueueStudioJob(db, input);
  assert.equal(first.created, true);
  assert.equal(second.created, false);
  assert.equal(first.job.job_id, second.job.job_id);
  assert.equal(db.state.jobs.size, 1);
});

test("a failed render job is retried with a fresh queued job and the retry is idempotent", async () => {
  const db = fakeDb();
  await upsertStudioProject(db, { projectId:"story-retry", ownerUserId:"u9", studioType:"story",
    sourceTable:"projects", status:"images_ready" });
  const input = { projectId:"story-retry", ownerUserId:"u9", studioType:"story",
    stage:"story_render", idempotencyKey:"story-retry:render:r1" };
  const first = await enqueueStudioJob(db, input);
  db.state.jobs.get(first.job.job_id).status = "failed";

  const retry = await enqueueStudioJob(db, input);
  const sameRetry = await enqueueStudioJob(db, input);
  assert.equal(retry.created, true);
  assert.equal(retry.job.status, "queued");
  assert.notEqual(retry.job.job_id, first.job.job_id);
  assert.equal(sameRetry.created, false);
  assert.equal(sameRetry.job.job_id, retry.job.job_id);

  const started = await startStudioJob(db, retry.job.job_id, "github-actions:story-retry", 900);
  assert.equal(started.status, "running");
  assert.equal(started.lease_owner, "github-actions:story-retry");
});

test("worker leases, heartbeat and completion are owner-bound", async () => {
  const db = fakeDb();
  await upsertStudioProject(db, { projectId:"story-2", ownerUserId:"u2", studioType:"story", sourceTable:"projects", status:"images_ready" });
  await enqueueStudioJob(db, { projectId:"story-2", ownerUserId:"u2", studioType:"story", stage:"render", idempotencyKey:"story-2:render:r1" });
  const claimed = await claimNextStudioJob(db, "worker-a", 120);
  assert.equal(claimed.status, "running");
  assert.equal(await heartbeatStudioJob(db, claimed.job_id, "worker-b"), false);
  assert.equal(await heartbeatStudioJob(db, claimed.job_id, "worker-a"), true);
  assert.equal(await finishStudioJob(db, claimed.job_id, "worker-b", "succeeded"), false);
  assert.equal(await finishStudioJob(db, claimed.job_id, "worker-a", "succeeded", { mp4: "drive-id" }), true);
  assert.equal(db.state.jobs.get(claimed.job_id).status, "succeeded");
});

test("project cancellation cancels queued jobs and requests running workers to stop", async () => {
  const db = fakeDb();
  await upsertStudioProject(db, { projectId:"reel-1", ownerUserId:"u3", studioType:"reels", sourceTable:"reel_projects", status:"rendering" });
  await enqueueStudioJob(db, { projectId:"reel-1", ownerUserId:"u3", studioType:"reels", stage:"images", idempotencyKey:"reel-1:images:r1" });
  await enqueueStudioJob(db, { projectId:"reel-1", ownerUserId:"u3", studioType:"reels", stage:"render", idempotencyKey:"reel-1:render:r1" });
  const running = await claimNextStudioJob(db, "worker-r", 120);
  const result = await requestProjectJobsCancellation(db, "reel-1", "u3");
  assert.equal(result.queuedCancelled, 1);
  assert.equal(result.runningCancellationRequested, 1);
  assert.equal(db.state.jobs.get(running.job_id).status, "cancel_requested");
  const rows = await listStudioProjectJobs(db, "reel-1", "u3");
  assert.equal(rows.results.length, 2);
  assert.equal(rows.results.filter((j) => j.status === "cancelled").length, 1);
});

test("external render worker starts only the job it was assigned", async () => {
  const db = fakeDb();
  await upsertStudioProject(db, { projectId:"story-3", ownerUserId:"u3", studioType:"story", sourceTable:"projects", status:"images_ready" });
  const queued = await enqueueStudioJob(db, { projectId:"story-3", ownerUserId:"u3", studioType:"story", stage:"render", idempotencyKey:"story-3:render:r1" });
  const started = await startStudioJob(db, queued.job.job_id, "github-actions:story-3", 900);
  assert.equal(started.status, "running");
  assert.equal(started.lease_owner, "github-actions:story-3");
  assert.equal(await startStudioJob(db, queued.job.job_id, "another-worker", 900), null);
});

test("legacy renderer completion resolves the current shared job by project", async () => {
  const db = fakeDb();
  await upsertStudioProject(db, { projectId:"news-2", ownerUserId:"u4", studioType:"news", sourceTable:"commentary_projects", status:"render_queued" });
  const queued = await enqueueStudioJob(db, { projectId:"news-2", ownerUserId:"u4", studioType:"news", stage:"news_render", idempotencyKey:"news-2:render:r1" });
  await startStudioJob(db, queued.job.job_id, "github-actions:news:news-2", 900);
  assert.equal(await finishCurrentStudioProjectJob(db, "news-2", "u4", "succeeded", { drive_file_id:"file-1" }), true);
  assert.equal(db.state.jobs.get(queued.job.job_id).status, "succeeded");
});
