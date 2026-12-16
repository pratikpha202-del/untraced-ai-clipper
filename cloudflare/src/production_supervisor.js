// Conservative recovery policy for the production supervisor.
// Only retry operations that are idempotent and preserve completed project assets.
export function classifyProductionError(error) {
  const message = String(error?.message || error || "").toLowerCase();
  const status = Number(error?.status || error?.httpStatus || error?.response?.status || 0);
  if (/too many subrequests by single worker invocation|subrequest limit exceeded|too many subrequests/i.test(message)) {
    return { category: "worker_subrequest_limit", recoverable: true, action: "split_into_durable_attempts" };
  }
  if (status === 429 || /http\s*429|429 too many requests|too many requests|retry after|rate.?limit|quota exceeded|resource exhausted|cooling until/.test(message)) {
    return { category: "rate_limited", recoverable: true, action: "wait_for_provider_cooldown" };
  }
  if ([500, 502, 503, 504, 524].includes(status) || /http (500|502|503|504|524)|temporar(?:y|ily)|network|fetch failed|socket|timeout|timed out|connection reset|service unavailable|overloaded/.test(message)) {
    return { category: "transient_provider", recoverable: true, action: "bounded_retry" };
  }
  if (/invalid .*json|malformed .*json|failed_generation|provider returned no text/.test(message)) {
    return { category: "invalid_provider_output", recoverable: true, action: "regenerate_and_validate" };
  }
  if (/missing.*(key|token|credential)|unauthorized|forbidden|permission|not configured|invalid api key/.test(message) || status === 401 || status === 403) {
    return { category: "credential_or_permission", recoverable: false, action: "user_action_required" };
  }
  return { category: "unknown", recoverable: false, action: "manual_review" };
}

// Scene-pack generation is checkpointed and idempotent: saved character bibles
// and numbered prompts are reused. Do not retry image generation/render here;
// those stages can consume quota or create external side effects.
export function canAutoRepairStage(stage, diagnosis) {
  return /^(Character and scene preparation|Scene prompt generation(?: \(Scene Agent\))?|Narration audio generation(?: \(Narration Agent\))?)$/i.test(String(stage || "")) &&
    diagnosis?.recoverable === true &&
    ["transient_provider", "invalid_provider_output", "rate_limited", "worker_subrequest_limit"].includes(diagnosis.category);
}


// An image handoff is not complete merely because the stage returned. The
// supervisor must distinguish a fully saved image set from a queued continuation
// and from a failed/unavailable continuation before it can dispatch rendering.
export function classifyImageStageResult(result) {
  if (!result || typeof result !== "object") {
    return { state: "blocked", reason: "Image Agent returned no checkpoint result." };
  }
  if (result.status === "images_ready" || result.project_status === "images_ready" ||
      (result.status === "ready" && result.skipped === true)) {
    return { state: "ready" };
  }
  if (result.status === "images_generating" && result.queued === true) {
    return { state: "queued" };
  }
  const generated = Number(result.generated || 0);
  const total = Number(result.total || 0);
  const reason = result.queued === false
    ? "Image continuation could not be queued."
    : result.status === "awaiting_flow_images"
      ? "Image Agent is waiting for external Flow image files."
      : "Image Agent has not completed all scene-image checkpoints.";
  return { state: "blocked", reason, generated, total, status: String(result.status || "unknown") };
}


// A project marked awaiting video approval is not necessarily rendering.
// Treat it as in-flight only when the render runner actually accepted the job.
export function shouldSkipRenderDispatch(project = {}) {
  const status = String(project?.status || "");
  if (status === "video_approved") return true;
  if (status !== "awaiting_video_approval") return false;
  return ["queued", "running", "completed", "delivered_for_approval"].includes(String(project?.render?.status || ""));
}


// Only the scheduled Master Manager may reopen the false-positive
// awaiting-video state, and only when no real render/delivery is in flight.
export function isEligibleForAutoRenderRecovery(project = {}, update = {}) {
  return update?.auto_render_recovery === true
    && project?.status === "awaiting_video_approval"
    && !shouldSkipRenderDispatch(project);
}
