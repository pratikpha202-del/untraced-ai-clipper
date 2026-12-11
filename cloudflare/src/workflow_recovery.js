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
