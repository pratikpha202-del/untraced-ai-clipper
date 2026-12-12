export function classifyImageRecoveryStatus(imageStatus, checkpointUpdatedAt, nowIso = new Date().toISOString()) {
  const status = String(imageStatus || "missing");
  if (status === "generating") {
    return { eligible: true, decision: "checking_workflow_lock", reason: "stale_generation_checkpoint" };
  }
  if (status === "paused_daily_free_limit" || status === "paused_daily_neuron_limit") {
    const checkpointDay = String(checkpointUpdatedAt || "").slice(0, 10);
    const today = String(nowIso || "").slice(0, 10);
    if (checkpointDay && today && checkpointDay < today) {
      return { eligible: true, decision: "checking_workflow_lock", reason: "daily_quota_reset_due" };
    }
    return { eligible: false, decision: "waiting_for_daily_quota_reset", reason: "quota_reset_not_reached" };
  }
  if (status === "awaiting_flow_images") {
    return { eligible: false, decision: "waiting_for_manual_flow_assets", reason: "flow_assets_required" };
  }
  return {
    eligible: false,
    decision: "blocked_unsupported_image_state",
    reason: status === "missing" ? "image_status_missing" : "image_state_not_recoverable"
  };
}
