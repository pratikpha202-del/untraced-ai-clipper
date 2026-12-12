/**
 * Create a Cloudflare Workflow instance without mistaking a stale duplicate
 * ID for a live handoff. A duplicate is successful only while its instance is
 * still queued/running/waiting; terminal instances are left for a fresh ID.
 */
export async function createOrInspectWorkflow(binding, id, params) {
  if (!binding?.create || !binding?.get || !String(id || "").trim()) {
    throw new Error("A Workflow binding, instance ID and params are required.");
  }
  try {
    await binding.create({ id, params: { update: params } });
    return { queued: true, created: true, status: "queued" };
  } catch (error) {
    const message = String(error?.message || error);
    if (!/already exists|duplicate|conflict|instance\.already_exists/i.test(message)) throw error;
    try {
      const instance = await binding.get(id);
      const snapshot = await instance.status();
      const status = String(snapshot?.status || "unknown");
      const normalized = status.toLowerCase().replace(/[^a-z]/g, "");
      if (["queued", "running", "waiting", "waitingforpause"].includes(normalized)) {
        return { queued: true, existing: true, status };
      }
      return {
        queued: false,
        existing: true,
        status,
        error: String(snapshot?.error?.message || snapshot?.error || "")
      };
    } catch (lookupError) {
      return {
        queued: false,
        existing: true,
        status: "status_unavailable",
        error: String(lookupError?.message || lookupError)
      };
    }
  }
}


/**
 * A project lock may outlive a crashed/terminal Workflow instance. Release it
 * only after inspecting the owning instance and confirming that it is terminal.
 * Active or uninspectable instances remain protected from overlapping work.
 */
export async function inspectAndReleaseTerminalWorkflowLock(db, binding, projectId) {
  if (!db?.prepare || !binding?.get || !String(projectId || "").trim()) {
    throw new Error("A D1 database, Workflow binding and project ID are required.");
  }
  const lock = await db.prepare(
    "SELECT owner_id, lease_expires_at FROM production_workflow_locks WHERE project_id = ?"
  ).bind(String(projectId)).first();
  if (!lock) return { recover: true, reason: "no_lock" };
  if (!lock.lease_expires_at || Date.parse(lock.lease_expires_at) <= Date.now()) {
    return { recover: true, reason: "expired_lock", owner_id: lock.owner_id || "" };
  }
  if (!lock.owner_id) return { recover: false, reason: "lock_owner_missing" };
  let status;
  try {
    const instance = await binding.get(String(lock.owner_id));
    const snapshot = await instance.status();
    status = String(snapshot?.status || "unknown");
  } catch (error) {
    return {
      recover: false,
      reason: "owner_status_unavailable",
      owner_id: String(lock.owner_id),
      error: String(error?.message || error)
    };
  }
  const normalized = status.toLowerCase().replace(/[^a-z]/g, "");
  if (["queued", "running", "waiting", "waitingforpause", "paused", "sleeping", "pending"].includes(normalized)) {
    return { recover: false, reason: "owner_active", owner_id: String(lock.owner_id), status };
  }
  // Fail closed: only documented terminal states may release a non-expired
  // lease. Unknown/new platform states must never be mistaken for completion.
  const terminalStatuses = new Set(["complete", "completed", "errored", "failed", "terminated", "cancelled", "canceled"]);
  if (!terminalStatuses.has(normalized)) {
    return { recover: false, reason: "owner_status_not_terminal", owner_id: String(lock.owner_id), status };
  }
  const deleted = await db.prepare(
    "DELETE FROM production_workflow_locks WHERE project_id = ? AND owner_id = ? AND lease_expires_at = ?"
  ).bind(String(projectId), String(lock.owner_id), String(lock.lease_expires_at)).run();
  const changes = Number(deleted?.meta?.changes ?? deleted?.meta?.rows_written ?? 0);
  if (changes > 0) {
    return { recover: true, reason: "terminal_owner_lock_released", owner_id: String(lock.owner_id), status };
  }
  const latest = await db.prepare(
    "SELECT owner_id, lease_expires_at FROM production_workflow_locks WHERE project_id = ?"
  ).bind(String(projectId)).first();
  if (!latest || Date.parse(latest.lease_expires_at || "") <= Date.now()) {
    return { recover: true, reason: "lock_changed_or_expired", status };
  }
  return { recover: false, reason: "lock_replaced_concurrently", owner_id: String(latest.owner_id || "") };
}
