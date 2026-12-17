/**
 * Reusable UNTRACED production-agent orchestration.
 *
 * The Master Agent owns the plan; specialist agents own one bounded stage.
 * Durable Workflow step.do() provides checkpointing/retries, so completed
 * stages are not re-run when a workflow resumes.
 */
export const AGENT_CATALOG = Object.freeze({
  script: { id: "script", name: "Script Agent", scheduled_in_current_plan: false, responsibility: "Pre-production script approval happens before the specialist production workflow" },
  voice: { id: "voice", name: "Narration Agent", scheduled_in_current_plan: true, responsibility: "Generate narration-only audio after the storyboard is complete" },
  character: { id: "character", name: "Character Agent", scheduled_in_current_plan: true, responsibility: "Create the Character Bible and lock visual identities once" },
  character_references: { id: "character_references", name: "Character Asset Agent", scheduled_in_current_plan: true, responsibility: "Create/reuse canonical 2D reference and rig assets from the locked Character Bible; never redefine identities" },
  scene: { id: "scene", name: "Scene Agent", scheduled_in_current_plan: true, responsibility: "Complete shot-by-shot storyboard, dialogue assignment and location descriptions" },
  flow: { id: "flow", name: "Flow Agent", scheduled_in_current_plan: true, responsibility: "Build the timed animatic, continuity map and production manifest" },
  image: { id: "image", name: "Image Agent", scheduled_in_current_plan: true, responsibility: "Generate scene/location keyframes only after the storyboard and animatic are ready" },
  animation: { id: "animation", name: "Animation Agent", scheduled_in_current_plan: false, responsibility: "Animation is executed by the owned 2D render runner, not a separate orchestrated agent" },
  audio: { id: "audio", name: "Dialogue Audio Agent", scheduled_in_current_plan: true, responsibility: "Generate only script-approved scene-specific character dialogue" },
  editor: { id: "editor", name: "Editor Agent", scheduled_in_current_plan: true, responsibility: "Assemble animated scenes, sound mix and final export" },
  qa: { id: "qa", name: "Embedded Final QC", scheduled_in_current_plan: false, responsibility: "Not a separate scheduled agent; final_video_qc.py performs MP4 stream, aspect, duration and freeze checks inside the render job" },
  image_qc: { id: "image_qc", name: "Image Quality Supervisor", scheduled_in_current_plan: true, responsibility: "Review generated keyframes for anatomy, identity, colour and scene accuracy before rendering" },
  publish: { id: "publish", name: "Publishing Agent", scheduled_in_current_plan: false, responsibility: "Publishing remains a separate post-render approval/publish integration" }
});

const TASKS = Object.freeze({
  character: { agent: "character", dependsOn: [], timeout: "1 hour", retries: { limit: 2, delay: "20 seconds", backoff: "exponential" } },
  character_references: { agent: "character_references", dependsOn: ["character", "scene"], timeout: "45 minutes", retries: { limit: 1, delay: "30 seconds", backoff: "exponential" }, handlerOwnsSteps: true },
  scene: { agent: "scene", dependsOn: ["character"], timeout: "1 hour", retries: { limit: 2, delay: "20 seconds", backoff: "exponential" }, handlerOwnsSteps: true },
  voice: { agent: "voice", dependsOn: ["scene"], timeout: "1 hour", retries: { limit: 2, delay: "20 seconds", backoff: "exponential" } },
  dialogue: { agent: "audio", dependsOn: ["scene", "voice"], timeout: "1 hour", retries: { limit: 2, delay: "20 seconds", backoff: "exponential" } },
  flow: { agent: "flow", dependsOn: ["scene", "dialogue"], timeout: "10 minutes", retries: { limit: 2, delay: "20 seconds", backoff: "exponential" } },
  images: { agent: "image", dependsOn: ["flow"], timeout: "1 hour", retries: { limit: 1, delay: "30 seconds", backoff: "exponential" }, handlerOwnsSteps: true },
  image_qc: { agent: "image_qc", dependsOn: ["images"], timeout: "1 hour", retries: { limit: 1, delay: "30 seconds", backoff: "exponential" } },
  render: { agent: "editor", dependsOn: ["image_qc"], timeout: "1 hour", retries: { limit: 1, delay: "30 seconds", backoff: "exponential" } }
});

const MODES = Object.freeze({
  full: ["character", "scene", "character_references", "voice", "dialogue", "flow", "images", "image_qc", "render"],
  pack: ["character", "character_references", "flow", "images", "image_qc", "render"],
  images: ["character", "character_references", "images", "image_qc", "render"],
  scene_resume: ["character", "scene", "character_references", "voice", "dialogue", "flow", "images", "image_qc", "render"],
  // Recover only the failed dialogue stage, then continue through the existing
  // Flow/Image/Render gates without regenerating approved upstream assets.
  dialogue_resume: ["dialogue", "flow", "images", "image_qc", "render"],
  // Retry only narration after a TTS cooldown; scene recovery is queued separately.
  narration_resume: ["character", "scene", "character_references", "voice", "dialogue", "flow", "images", "image_qc", "render"],
  // Render-only recovery is admitted only by the Master Manager after the
  // project already has approved script, scene prompts, voice and image files.
  // It must never replay upstream generation stages.
  render_recovery: ["render"]
});

export function listProductionAgents() {
  return Object.values(AGENT_CATALOG).map((agent) => ({ ...agent }));
}

/**
 * Build a script-independent plan. The project content is always runtime input;
 * no story, character, scene count or asset path is hard-coded here.
 */
export function buildProductionAgentPlan(mode = "full", options = {}) {
  const selectedMode = MODES[mode];
  if (!selectedMode) throw new Error("Unknown production plan mode: " + mode);
  // Preview-first production intentionally skips visual QC until the first
  // complete episode has been rendered and reviewed. Image generation remains
  // a hard prerequisite; only the visual-QC gate is bypassed.
  const deferVisualQc = options.deferVisualQc === true;
  const selected = selectedMode.filter((taskId) => !(deferVisualQc && taskId === "image_qc"));
  const included = new Set(selected);
  return selected.map((taskId) => {
    const task = TASKS[taskId];
    const dependencies = taskId === "render" && deferVisualQc
      ? ["images"]
      : task.dependsOn;
    return {
      task_id: taskId,
      agent: { ...AGENT_CATALOG[task.agent] },
      depends_on: dependencies.filter((dependency) => included.has(dependency)),
      timeout: task.timeout,
      retries: { ...task.retries },
      handler_owns_steps: Boolean(task.handlerOwnsSteps)
    };
  });
}

/**
 * Execute a validated plan through durable workflow steps. Each specialist has
 * its own checkpoint name and retry boundary. A failed agent stops downstream
 * work while preserving prior successful durable steps.
 */
export async function runProductionAgentPlan({
  plan, step, handlers, onAgentStatus = async () => {}, maxConcurrency = 1
}) {
  if (!Array.isArray(plan) || !plan.length) throw new Error("A non-empty agent plan is required.");
  if (!step || typeof step.do !== "function") throw new Error("A Durable Workflow step runner is required.");
  const concurrency = Math.max(1, Math.min(8, Math.floor(Number(maxConcurrency) || 1)));
  const completed = new Set();
  const results = {};
  const known = new Set(plan.map((item) => item.task_id));
  const positions = new Map(plan.map((item, index) => [item.task_id, index]));

  for (const item of plan) {
    if (!item?.task_id || !item.agent?.id || !known.has(item.task_id)) {
      throw new Error("Invalid production agent task definition.");
    }
    if (!Array.isArray(item.depends_on) ||
        item.depends_on.some((dependency) => !known.has(dependency) ||
          positions.get(dependency) >= positions.get(item.task_id))) {
      throw new Error("Agent " + item.agent.id + " has an unmet or out-of-order dependency.");
    }
    if (typeof handlers?.[item.task_id] !== "function") {
      throw new Error("No handler registered for agent task: " + item.task_id);
    }
  }

  const pending = new Set(plan.map((item) => item.task_id));
  while (pending.size) {
    const characterResult = results.character || {};
    const characterProduction = characterResult.production || {};
    const narratorOnly = characterProduction.narrator_only === true
      || characterProduction.story_blueprint?.narrator_only === true
      || characterResult.narrator_only === true;
    if (narratorOnly) {
      for (const taskId of ["character_references", "dialogue"]) {
        if (!pending.has(taskId)) continue;
        const skippedTask = plan.find((item) => item.task_id === taskId);
        pending.delete(taskId);
        completed.add(taskId);
        results[taskId] = { skipped: true, reason: "narrator_only_documentary_no_visible_characters" };
        if (skippedTask) {
          await onAgentStatus({
            status: "completed",
            task_id: taskId,
            agent: skippedTask.agent,
            result: results[taskId]
          });
        }
      }
    }
    const ready = plan.filter((item) => pending.has(item.task_id) &&
      item.depends_on.every((dependency) => completed.has(dependency))).slice(0, concurrency);
    if (!ready.length) throw new Error("Production agent plan contains an unresolved dependency cycle.");

    const settled = await Promise.allSettled(ready.map(async (item) => {
      const handler = handlers[item.task_id];
      await onAgentStatus({ status: "running", task_id: item.task_id, agent: item.agent });
      const value = item.handler_owns_steps
        ? await handler({ task_id: item.task_id, agent: item.agent, step })
        : await step.do(
            "agent-" + item.task_id,
            { retries: item.retries, timeout: item.timeout },
            async () => handler({ task_id: item.task_id, agent: item.agent })
          );

      const resultStatus = String(value?.status || "").toLowerCase();
      const deferred = value?.paused === true || value?.blocked === true || (
        value?.skipped !== true && [
          "pending", "waiting", "paused", "images_generating", "pending_stylization_retry",
          "pending_visual_qc_retry", "paused_daily_free_limit", "paused_daily_neuron_limit"
        ].includes(resultStatus)
      );
      if (deferred) {
        await onAgentStatus({ status: "waiting", task_id: item.task_id, agent: item.agent, result: value });
        return { item, value, deferred: true };
      }
      await onAgentStatus({ status: "completed", task_id: item.task_id, agent: item.agent });
      return { item, value, deferred: false };
    }));

    const failure = settled.find((item) => item.status === "rejected");
    for (const outcome of settled) {
      if (outcome.status !== "fulfilled") continue;
      const { item, value, deferred } = outcome.value;
      results[item.task_id] = value;
      if (!deferred) {
        completed.add(item.task_id);
        pending.delete(item.task_id);
      }
    }
    if (failure) throw failure.reason;

    const waiting = settled.find((item) => item.status === "fulfilled" && item.value.deferred);
    if (waiting) {
      return {
        status: "waiting",
        waiting_on: waiting.value.item.task_id,
        completed: plan.filter((item) => completed.has(item.task_id)).map((item) => item.task_id),
        results
      };
    }
  }
  return {
    status: "completed",
    completed: plan.filter((item) => completed.has(item.task_id)).map((item) => item.task_id),
    results
  };
}
