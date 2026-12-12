const STAGES = Object.freeze({
  animation_authoring: "animation",
  animation_render: "animation",
  compositing: "compositing",
  mastering: "compositing",
  final_qc: "render_qc"
});

const ASPECTS = new Set(["all", "9:16", "16:9", "4:5"]);

export function normalizeRenderStageEvent(event) {
  if (!event || event.event !== "stage") return null;
  const stage = String(event.stage || "");
  const status = String(event.stage_status || "");
  const aspect = String(event.aspect || "all");
  if (!Object.prototype.hasOwnProperty.call(STAGES, stage) ||
      !["running", "completed", "failed"].includes(status) ||
      !ASPECTS.has(aspect)) return null;
  return {
    stage,
    status,
    aspect,
    runId: String(event.run_id || event.event_id || ""),
    department: STAGES[stage],
    taskKey: stage + (aspect === "all" ? "" : "-" + aspect.replace(":", "x"))
  };
}

export function updateRenderPipelineStages(existing, normalized, updatedAt) {
  if (!normalized || !normalized.stage || !normalized.aspect) {
    throw new Error("A normalized render stage event is required.");
  }
  const current = existing && typeof existing === "object" && !Array.isArray(existing) ? existing : {};
  const aspectStages = current[normalized.aspect] && typeof current[normalized.aspect] === "object"
    ? current[normalized.aspect] : {};
  const previous = aspectStages[normalized.stage];
  const sameRun = previous?.run_id && previous.run_id === normalized.runId;
  const previousTerminal = ["completed", "failed"].includes(String(previous?.status || ""));
  if (sameRun && previousTerminal && normalized.status === "running") return current;
  return {
    ...current,
    [normalized.aspect]: {
      ...aspectStages,
      [normalized.stage]: {
        status: normalized.status,
        run_id: normalized.runId,
        updated_at: String(updatedAt || new Date().toISOString())
      }
    }
  };
}
