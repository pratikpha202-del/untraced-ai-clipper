const STUDIO_TYPES = new Set(["story", "news", "deep", "reels"]);
const SOURCE_TABLES = new Set(["projects", "commentary_projects", "reel_projects"]);
const TERMINAL_JOB_STATES = new Set(["succeeded", "failed", "cancelled"]);

function requiredText(value, label) {
  const text = String(value ?? "").trim();
  if (!text) throw new Error(label + " is required.");
  return text;
}

function jsonObject(value) {
  return JSON.stringify(value && typeof value === "object" && !Array.isArray(value) ? value : {});
}

function changes(result) {
  return Number(result?.meta?.changes || 0);
}

export async function recordStudioProjectEvent(db, event = {}) {
  if (!db?.prepare) return false;
  const projectId = requiredText(event.projectId, "Project ID");
  const eventId = String(event.eventId || crypto.randomUUID());
  await db.prepare(
    "INSERT OR IGNORE INTO studio_project_events (event_id, project_id, job_id, event_type, stage, status, message, payload_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
  ).bind(
    eventId, projectId, String(event.jobId || ""), requiredText(event.eventType, "Event type"),
    String(event.stage || ""), String(event.status || ""), String(event.message || "").slice(0, 1000),
    jsonObject(event.payload), String(event.createdAt || new Date().toISOString())
  ).run();
  return true;
}

export async function upsertStudioProject(db, project = {}) {
  if (!db?.prepare) throw new Error("A D1 database is required.");
  const projectId = requiredText(project.projectId, "Project ID");
  const ownerUserId = requiredText(project.ownerUserId, "Owner user ID");
  const studioType = requiredText(project.studioType, "Studio type");
  const sourceTable = requiredText(project.sourceTable, "Source table");
  if (!STUDIO_TYPES.has(studioType)) throw new Error("Unsupported Studio type.");
  if (!SOURCE_TABLES.has(sourceTable)) throw new Error("Unsupported source table.");
  const progress = Math.max(0, Math.min(100, Math.floor(Number(project.progressPercent) || 0)));
  const now = String(project.updatedAt || new Date().toISOString());
  const createdAt = String(project.createdAt || now);
  const result = await db.prepare(
    `INSERT INTO studio_projects
      (project_id, owner_user_id, studio_type, source_table, status, stage, progress_percent, current_job_id, last_error, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(project_id) DO UPDATE SET
       status = excluded.status,
       stage = excluded.stage,
       progress_percent = excluded.progress_percent,
       current_job_id = COALESCE(excluded.current_job_id, studio_projects.current_job_id),
       last_error = excluded.last_error,
       updated_at = excluded.updated_at
     WHERE studio_projects.owner_user_id = excluded.owner_user_id
       AND studio_projects.studio_type = excluded.studio_type
       AND studio_projects.source_table = excluded.source_table`
  ).bind(
    projectId, ownerUserId, studioType, sourceTable,
    String(project.status || "created"), String(project.stage || project.status || "created"),
    progress, project.currentJobId || null, project.lastError ? String(project.lastError).slice(0, 500) : null,
    createdAt, now
  ).run();
  if (result?.success === false) throw new Error("Could not synchronize the Studio project registry.");
  return changes(result) > 0;
}

export async function enqueueStudioJob(db, job = {}) {
  if (!db?.prepare) throw new Error("A D1 database is required.");
  const projectId = requiredText(job.projectId, "Project ID");
  const ownerUserId = requiredText(job.ownerUserId, "Owner user ID");
  const studioType = requiredText(job.studioType, "Studio type");
  const stage = requiredText(job.stage, "Job stage");
  const idempotencyKey = requiredText(job.idempotencyKey, "Idempotency key");
  if (!STUDIO_TYPES.has(studioType)) throw new Error("Unsupported Studio type.");
  const now = String(job.createdAt || new Date().toISOString());
  const jobId = String(job.jobId || ("job_" + crypto.randomUUID()));
  const maxAttempts = Math.max(1, Math.min(10, Math.floor(Number(job.maxAttempts) || 3)));
  // Keep retries idempotent without ever trying to start a terminal job.
  // The base key identifies the logical stage/revision; retry keys identify
  // each new execution attempt. Deterministic retry keys make concurrent callers converge.
  const latest = await db.prepare(
    "SELECT * FROM studio_jobs WHERE idempotency_key = ? OR substr(idempotency_key, 1, length(?) + 7) = ? ORDER BY rowid DESC LIMIT 1"
  ).bind(idempotencyKey, idempotencyKey, idempotencyKey + ":retry:").first();
  let effectiveIdempotencyKey = idempotencyKey;
  if (latest && TERMINAL_JOB_STATES.has(String(latest.status)) &&
      ["failed", "cancelled"].includes(String(latest.status))) {
    effectiveIdempotencyKey = String(latest.idempotency_key) + ":retry:1";
  } else if (latest) {
    effectiveIdempotencyKey = String(latest.idempotency_key);
  }
  const inserted = await db.prepare(
    "INSERT OR IGNORE INTO studio_jobs (job_id, project_id, owner_user_id, studio_type, stage, status, idempotency_key, payload_json, attempt_count, max_attempts, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, 0, ?, ?, ?)"
  ).bind(jobId, projectId, ownerUserId, studioType, stage, effectiveIdempotencyKey, jsonObject(job.payload), maxAttempts, now, now).run();
  const saved = await db.prepare("SELECT * FROM studio_jobs WHERE idempotency_key = ?").bind(effectiveIdempotencyKey).first();
  if (!saved) throw new Error("Studio job was not saved.");
  if (String(saved.project_id) !== projectId || String(saved.owner_user_id) !== ownerUserId ||
      String(saved.studio_type) !== studioType || String(saved.stage) !== stage) {
    throw new Error("Idempotency key is already bound to a different Studio job.");
  }
  await db.prepare(
    "UPDATE studio_projects SET current_job_id = ?, updated_at = ? WHERE project_id = ? AND owner_user_id = ?"
  ).bind(saved.job_id, now, projectId, ownerUserId).run();
  if (changes(inserted) > 0) {
    await recordStudioProjectEvent(db, {
      projectId, jobId: saved.job_id, eventType: "job_queued", stage, status: "queued",
      message: "Job queued", payload: { idempotency_key: idempotencyKey }, createdAt: now
    });
  }
  return { created: changes(inserted) > 0, job: saved };
}

export async function startStudioJob(db, jobId, workerId, leaseSeconds = 5400) {
  if (!db?.prepare) throw new Error("A D1 database is required.");
  const worker = requiredText(workerId, "Worker ID");
  const now = new Date().toISOString();
  const leaseUntil = new Date(Date.now() + Math.max(30, Math.min(14400, Number(leaseSeconds) || 5400)) * 1000).toISOString();
  const started = await db.prepare(
    "UPDATE studio_jobs SET status = 'running', lease_owner = ?, lease_expires_at = ?, heartbeat_at = ?, attempt_count = attempt_count + 1, updated_at = ? WHERE job_id = ? AND status = 'queued' RETURNING *"
  ).bind(worker, leaseUntil, now, now, String(jobId)).first();
  if (started) {
    await recordStudioProjectEvent(db, {
      projectId: started.project_id, jobId: started.job_id, eventType: "job_started",
      stage: started.stage, status: "running", message: "Job dispatched to " + worker, createdAt: now
    });
  }
  return started || null;
}

export async function claimNextStudioJob(db, workerId, leaseSeconds = 300) {
  if (!db?.prepare) throw new Error("A D1 database is required.");
  const worker = requiredText(workerId, "Worker ID");
  const now = new Date().toISOString();
  const leaseUntil = new Date(Date.now() + Math.max(30, Math.min(3600, Number(leaseSeconds) || 300)) * 1000).toISOString();
  await db.prepare(
    "UPDATE studio_jobs SET status = 'failed', error_code = 'lease_expired_max_attempts', error_message = 'Worker lease expired after maximum attempts.', updated_at = ? WHERE status = 'running' AND lease_expires_at <= ? AND attempt_count >= max_attempts"
  ).bind(now, now).run();
  const result = await db.prepare(
    `UPDATE studio_jobs
       SET status = 'running', lease_owner = ?, lease_expires_at = ?, heartbeat_at = ?,
           attempt_count = attempt_count + 1, updated_at = ?
     WHERE job_id = (
       SELECT job_id FROM studio_jobs
       WHERE attempt_count < max_attempts
         AND (status = 'queued' OR (status = 'running' AND lease_expires_at <= ?))
       ORDER BY created_at ASC LIMIT 1
     )
       AND attempt_count < max_attempts
       AND (status = 'queued' OR (status = 'running' AND lease_expires_at <= ?))
     RETURNING *`
  ).bind(worker, leaseUntil, now, now, now, now).first();
  if (result) {
    await recordStudioProjectEvent(db, {
      projectId: result.project_id, jobId: result.job_id, eventType: "job_claimed",
      stage: result.stage, status: "running", message: "Job claimed by " + worker,
      createdAt: now
    });
  }
  return result || null;
}

export async function heartbeatStudioJob(db, jobId, workerId, leaseSeconds = 300) {
  if (!db?.prepare) return false;
  const now = new Date().toISOString();
  const leaseUntil = new Date(Date.now() + Math.max(30, Math.min(3600, Number(leaseSeconds) || 300)) * 1000).toISOString();
  const result = await db.prepare(
    "UPDATE studio_jobs SET heartbeat_at = ?, lease_expires_at = ?, updated_at = ? WHERE job_id = ? AND lease_owner = ? AND status = 'running'"
  ).bind(now, leaseUntil, now, String(jobId), String(workerId)).run();
  return changes(result) > 0;
}

export async function finishStudioJob(db, jobId, workerId, status, result = {}) {
  if (!db?.prepare) return false;
  if (!TERMINAL_JOB_STATES.has(String(status))) throw new Error("A terminal Studio job status is required.");
  const now = new Date().toISOString();
  const current = await db.prepare("SELECT project_id, owner_user_id, stage, status FROM studio_jobs WHERE job_id = ? AND lease_owner = ?")
    .bind(String(jobId), String(workerId)).first();
  if (!current || !["running", "cancel_requested"].includes(String(current.status))) return false;
  const finalStatus = current.status === "cancel_requested" ? "cancelled" : String(status);
  const message = result?.error ? String(result.error).slice(0, 700) : "";
  const updated = await db.prepare(
    "UPDATE studio_jobs SET status = ?, result_json = ?, error_code = ?, error_message = ?, lease_expires_at = NULL, updated_at = ? WHERE job_id = ? AND lease_owner = ? AND status IN ('running','cancel_requested')"
  ).bind(finalStatus, jsonObject(result), result?.errorCode ? String(result.errorCode).slice(0, 80) : null,
    message || null, now, String(jobId), String(workerId)).run();
  if (changes(updated) > 0) {
    await recordStudioProjectEvent(db, {
      projectId: current.project_id, jobId, eventType: "job_" + finalStatus,
      stage: current.stage, status: finalStatus, message: message || ("Job " + finalStatus),
      payload: result, createdAt: now
    });
    await db.prepare(
      "UPDATE studio_projects SET current_job_id = NULL, last_error = ?, updated_at = ? WHERE project_id = ? AND current_job_id = ?"
    ).bind(finalStatus === "failed" ? (message || "Job failed") : null, now, current.project_id, String(jobId)).run();
  }
  return changes(updated) > 0;
}

export async function finishCurrentStudioProjectJob(db, projectId, ownerUserId, status, result = {}) {
  if (!db?.prepare) return false;
  const row = await db.prepare(
    "SELECT j.job_id, j.lease_owner FROM studio_projects p JOIN studio_jobs j ON j.job_id = p.current_job_id WHERE p.project_id = ? AND p.owner_user_id = ?"
  ).bind(String(projectId), String(ownerUserId)).first();
  if (!row?.job_id || !row?.lease_owner) return false;
  return finishStudioJob(db, row.job_id, row.lease_owner, status, result);
}

export async function requestProjectJobsCancellation(db, projectId, ownerUserId) {
  if (!db?.prepare) throw new Error("A D1 database is required.");
  const project = requiredText(projectId, "Project ID");
  const owner = requiredText(ownerUserId, "Owner user ID");
  const now = new Date().toISOString();
  const queued = await db.prepare(
    "UPDATE studio_jobs SET status = 'cancelled', cancel_requested_at = ?, lease_expires_at = NULL, updated_at = ? WHERE project_id = ? AND owner_user_id = ? AND status = 'queued'"
  ).bind(now, now, project, owner).run();
  const running = await db.prepare(
    "UPDATE studio_jobs SET status = 'cancel_requested', cancel_requested_at = ?, updated_at = ? WHERE project_id = ? AND owner_user_id = ? AND status = 'running'"
  ).bind(now, now, project, owner).run();
  await recordStudioProjectEvent(db, {
    projectId: project, eventType: "project_jobs_cancel_requested", status: "cancel_requested",
    message: "Queued jobs cancelled; running jobs asked to stop.", payload: {
      queued_cancelled: changes(queued), running_cancel_requested: changes(running)
    }, createdAt: now
  });
  return { queuedCancelled: changes(queued), runningCancellationRequested: changes(running) };
}

export async function listStudioProjectJobs(db, projectId, ownerUserId) {
  if (!db?.prepare) throw new Error("A D1 database is required.");
  return db.prepare(
    "SELECT * FROM studio_jobs WHERE project_id = ? AND owner_user_id = ? ORDER BY created_at DESC"
  ).bind(String(projectId), String(ownerUserId)).all();
}
