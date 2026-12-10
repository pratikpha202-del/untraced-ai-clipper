const DEFAULT_LEASE_MS = 20 * 60 * 1000;

function validInput(db, projectId, ownerId) {
  if (!db?.prepare || !String(projectId || "").trim() || !String(ownerId || "").trim()) {
    throw new Error("A D1 database, project ID and workflow owner ID are required.");
  }
}

function changed(result) {
  return Number(result?.meta?.changes ?? result?.meta?.rows_written ?? 0) > 0;
}

export async function acquireProductionWorkflowLock(db, projectId, ownerId, activeStage = "queued", now = Date.now(), leaseMs = DEFAULT_LEASE_MS) {
  validInput(db, projectId, ownerId);
  const project = await db.prepare("SELECT status FROM projects WHERE project_id = ?").bind(String(projectId)).first();
  if (!project || ["cleanup_cancelled", "cancelled"].includes(project.status)) return false;
  const updatedAt = new Date(now).toISOString();
  const leaseExpiresAt = new Date(now + leaseMs).toISOString();
  const result = await db.prepare(`
    INSERT INTO production_workflow_locks (project_id, owner_id, active_stage, lease_expires_at, updated_at)
    VALUES (?, ?, ?, ?, ?)
    ON CONFLICT(project_id) DO UPDATE SET
      owner_id = excluded.owner_id,
      active_stage = excluded.active_stage,
      lease_expires_at = excluded.lease_expires_at,
      updated_at = excluded.updated_at
    WHERE production_workflow_locks.lease_expires_at <= excluded.updated_at
       OR production_workflow_locks.owner_id = excluded.owner_id
  `).bind(String(projectId), String(ownerId), String(activeStage), leaseExpiresAt, updatedAt).run();
  if (result?.meta && ("changes" in result.meta || "rows_written" in result.meta)) return changed(result);
  const row = await db.prepare("SELECT owner_id FROM production_workflow_locks WHERE project_id = ?").bind(String(projectId)).first();
  return String(row?.owner_id || "") === String(ownerId);
}

export async function acquireProductionWorkflowLockWithRetry(db, projectId, ownerId, activeStage = "queued", options = {}) {
  const attempts = Math.max(1, Math.min(30, Number(options.attempts) || 1));
  const wait = typeof options.wait === "function" ? options.wait : async () => {};
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    const now = typeof options.now === "function" ? options.now() : Date.now();
    const acquired = await acquireProductionWorkflowLock(
      db, projectId, ownerId, activeStage, now, Number(options.leaseMs) || DEFAULT_LEASE_MS
    );
    if (acquired) return true;
    if (attempt < attempts) await wait(attempt);
  }
  return false;
}

export async function heartbeatProductionWorkflowLock(db, projectId, ownerId, activeStage = "running", now = Date.now(), leaseMs = DEFAULT_LEASE_MS) {
  validInput(db, projectId, ownerId);
  const project = await db.prepare("SELECT status FROM projects WHERE project_id = ?").bind(String(projectId)).first();
  if (!project || ["cleanup_cancelled", "cancelled"].includes(project.status)) return false;
  const updatedAt = new Date(now).toISOString();
  const leaseExpiresAt = new Date(now + leaseMs).toISOString();
  const result = await db.prepare(
    "UPDATE production_workflow_locks SET active_stage = ?, lease_expires_at = ?, updated_at = ? WHERE project_id = ? AND owner_id = ?"
  ).bind(String(activeStage), leaseExpiresAt, updatedAt, String(projectId), String(ownerId)).run();
  if (result?.meta && ("changes" in result.meta || "rows_written" in result.meta)) return changed(result);
  const row = await db.prepare("SELECT owner_id FROM production_workflow_locks WHERE project_id = ?").bind(String(projectId)).first();
  return String(row?.owner_id || "") === String(ownerId);
}

export async function releaseProductionWorkflowLock(db, projectId, ownerId) {
  validInput(db, projectId, ownerId);
  const result = await db.prepare(
    "DELETE FROM production_workflow_locks WHERE project_id = ? AND owner_id = ?"
  ).bind(String(projectId), String(ownerId)).run();
  return changed(result);
}

export { DEFAULT_LEASE_MS };
