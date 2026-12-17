import test from "node:test";
import assert from "node:assert/strict";
import { AGENT_CATALOG, listProductionAgents, buildProductionAgentPlan, runProductionAgentPlan } from "../src/agent_orchestrator.js";
import { classifyProductionProgressState, hasCompleteScenePrompts, hasCompletedNarration } from "../src/telegram.js";
import { createImageResumeWorkflowId } from "../src/telegram.js";

test("catalog exposes reusable specialist agents for the complete production lifecycle", () => {
  const agents = listProductionAgents();
  assert.equal(agents.length, 13);
  assert.ok(agents.some((agent) => agent.id === "script"));
  assert.ok(agents.some((agent) => agent.id === "character"));
  assert.ok(agents.some((agent) => agent.id === "character_references"));
  assert.ok(agents.some((agent) => agent.id === "scene"));
  assert.ok(agents.some((agent) => agent.id === "qa"));
  assert.ok(agents.some((agent) => agent.id === "image_qc"));
  assert.ok(agents.some((agent) => agent.id === "publish"));
  assert.equal(AGENT_CATALOG.publish.scheduled_in_current_plan, false);
  assert.equal(AGENT_CATALOG.character.scheduled_in_current_plan, true);
  assert.equal(AGENT_CATALOG.character_references.scheduled_in_current_plan, true);
  assert.equal(AGENT_CATALOG.qa.scheduled_in_current_plan, false);
  assert.equal(AGENT_CATALOG.image_qc.scheduled_in_current_plan, true);
});

test("full production plan is generic and preserves specialist dependency order", () => {
  const plan = buildProductionAgentPlan("full");
  assert.deepEqual(plan.map((task) => task.task_id), ["character", "scene", "character_references", "voice", "dialogue", "flow", "images", "image_qc", "render"]);
  assert.deepEqual(plan[0].depends_on, []);
  assert.equal(plan[0].agent.id, "character");
  assert.deepEqual(plan[1].depends_on, ["character"]);
  assert.equal(plan[1].agent.id, "scene");
  assert.equal(plan[1].handler_owns_steps, true);
  assert.deepEqual(plan[2].depends_on, ["character", "scene"]);
  assert.equal(plan[2].agent.id, "character_references");
  assert.equal(plan[2].handler_owns_steps, true);
  assert.deepEqual(plan[3].depends_on, ["scene"]);
  assert.equal(plan[3].agent.id, "voice");
  assert.deepEqual(plan[4].depends_on, ["scene", "voice"]);
  assert.equal(plan[4].agent.id, "audio");
  assert.deepEqual(plan[5].depends_on, ["scene", "dialogue"]);
  assert.equal(plan[5].agent.id, "flow");
  assert.deepEqual(plan[6].depends_on, ["flow"]);
  assert.equal(plan[6].handler_owns_steps, true);
  assert.deepEqual(plan[7].depends_on, ["images"]);
  assert.equal(plan[7].agent.id, "image_qc");
  assert.deepEqual(plan[8].depends_on, ["image_qc"]);
});

test("resume plans omit completed upstream agents without breaking dependencies", () => {
  const pack = buildProductionAgentPlan("pack");
  assert.deepEqual(pack.map((task) => task.task_id), ["character", "character_references", "flow", "images", "image_qc", "render"]);
  assert.deepEqual(pack[0].depends_on, []);
  assert.deepEqual(pack[1].depends_on, ["character"]);
  assert.deepEqual(pack[2].depends_on, []);
  const images = buildProductionAgentPlan("images");
  assert.deepEqual(images.map((task) => task.task_id), ["character", "character_references", "images", "image_qc", "render"]);
  assert.deepEqual(images[0].depends_on, []);
  assert.deepEqual(images[1].depends_on, ["character"]);
  assert.deepEqual(images[2].depends_on, []);
  const sceneResume = buildProductionAgentPlan("scene_resume");
  assert.deepEqual(sceneResume.map((task) => task.task_id), ["character", "scene", "character_references", "voice", "dialogue", "flow", "images", "image_qc", "render"]);
  assert.deepEqual(sceneResume[0].depends_on, []);
  assert.deepEqual(sceneResume[1].depends_on, ["character"]);
  assert.equal(sceneResume[1].handler_owns_steps, true);
  assert.deepEqual(sceneResume[2].depends_on, ["character", "scene"]);
  assert.equal(sceneResume[2].handler_owns_steps, true);
  assert.deepEqual(sceneResume[3].depends_on, ["scene"]);
  assert.equal(sceneResume[3].agent.id, "voice");
  assert.deepEqual(sceneResume[4].depends_on, ["scene", "voice"]);
  assert.equal(sceneResume[4].agent.id, "audio");
  assert.deepEqual(sceneResume[5].depends_on, ["scene", "dialogue"]);
  assert.deepEqual(sceneResume[6].depends_on, ["flow"]);
  assert.deepEqual(sceneResume[7].depends_on, ["images"]);
  assert.deepEqual(sceneResume[8].depends_on, ["image_qc"]);
  assert.throws(() => buildProductionAgentPlan("unknown"), /Unknown production plan mode/);
});


test("narrator-only documentary skips character references and dialogue agents", async () => {
  const plan = buildProductionAgentPlan("full", { deferVisualQc: true });
  const called = [];
  const statuses = [];
  const handlers = Object.fromEntries(plan.map((task) => [task.task_id, async () => {
    called.push(task.task_id);
    if (task.task_id === "character") return { production: { narrator_only: true } };
    return { status: task.task_id === "images" ? "ready" : "completed" };
  }]));
  const result = await runProductionAgentPlan({
    plan,
    step: { async do(_name, _options, handler) { return handler(); } },
    handlers,
    onAgentStatus: async (event) => statuses.push(event.task_id + ":" + event.status)
  });
  assert.equal(result.status, "completed");
  assert.equal(called.includes("character_references"), false);
  assert.equal(called.includes("dialogue"), false);
  assert.equal(result.results.character_references.reason, "narrator_only_documentary_no_visible_characters");
  assert.equal(result.results.dialogue.reason, "narrator_only_documentary_no_visible_characters");
  assert.ok(called.includes("scene"));
  assert.ok(called.includes("voice"));
  assert.ok(called.includes("render"));
});

test("render recovery plan runs only Editor/Render and never replays upstream agents", async () => {
  const plan = buildProductionAgentPlan("render_recovery", { deferVisualQc: true });
  assert.deepEqual(plan.map((task) => task.task_id), ["render"]);
  assert.deepEqual(plan[0].depends_on, []);
  const called = [];
  const result = await runProductionAgentPlan({
    plan,
    step: { async do(name, options, handler) { called.push(name); return handler(); } },
    handlers: { render: async () => ({ status: "render_queued" }) }
  });
  assert.equal(result.status, "completed");
  assert.deepEqual(result.completed, ["render"]);
  assert.deepEqual(called, ["agent-render"]);
});

test("narration cooldown recovery reuses storyboard checkpoints before retrying voice", () => {
  const plan = buildProductionAgentPlan("narration_resume");
  assert.deepEqual(plan.map((task) => task.task_id), ["character", "scene", "character_references", "voice", "dialogue", "flow", "images", "image_qc", "render"]);
  assert.deepEqual(plan[0].depends_on, []);
  assert.equal(plan[0].agent.id, "character");
  assert.deepEqual(plan[1].depends_on, ["character"]);
  assert.deepEqual(plan[2].depends_on, ["character", "scene"]);
  assert.deepEqual(plan[3].depends_on, ["scene"]);
  assert.equal(plan[3].agent.id, "voice");
  assert.deepEqual(plan[4].depends_on, ["scene", "voice"]);
  assert.deepEqual(plan[5].depends_on, ["scene", "dialogue"]);
  assert.deepEqual(plan[6].depends_on, ["flow"]);
  assert.deepEqual(plan[8].depends_on, ["image_qc"]);
});

test("dialogue recovery plan resumes only dialogue and downstream saved-asset stages", () => {
  const plan = buildProductionAgentPlan("dialogue_resume", { deferVisualQc: true });
  assert.deepEqual(plan.map((task) => task.task_id), ["dialogue", "flow", "images", "render"]);
  assert.deepEqual(plan[0].depends_on, []);
  assert.deepEqual(plan[1].depends_on, ["dialogue"]);
  assert.deepEqual(plan[2].depends_on, ["flow"]);
  assert.deepEqual(plan[3].depends_on, ["images"]);
  assert.equal(plan.some((task) => ["character", "character_references", "scene", "voice"].includes(task.task_id)), false);
});

test("preview-first plans skip visual QC but keep completed images as a hard render prerequisite", async () => {
  for (const mode of ["full", "pack", "images", "scene_resume"]) {
    const plan = buildProductionAgentPlan(mode, { deferVisualQc: true });
    assert.equal(plan.some((task) => task.task_id === "image_qc"), false);
    const imagesIndex = plan.findIndex((task) => task.task_id === "images");
    const render = plan.find((task) => task.task_id === "render");
    assert.ok(imagesIndex >= 0);
    assert.deepEqual(render.depends_on, ["images"]);
  }

  const plan = buildProductionAgentPlan("images", { deferVisualQc: true });
  const called = [];
  const step = { async do(name, options, handler) { return handler(); } };
  const handlers = Object.fromEntries(plan.map((task) => [task.task_id, async () => {
    called.push(task.task_id);
    if (task.task_id === "images") return { status: "ready", generated: 41, total: 41 };
    return { status: "render_queued" };
  }]));
  const result = await runProductionAgentPlan({ plan, step, handlers });
  assert.equal(result.status, "completed");
  assert.deepEqual(called, ["character", "character_references", "images", "render"]);
  assert.equal(called.includes("image_qc"), false);
});

test("preview-first image batches wait for all scenes even when continuation is queued", async () => {
  const plan = buildProductionAgentPlan("images", { deferVisualQc: true });
  const called = [];
  const step = { async do(name, options, handler) { return handler(); } };
  const handlers = Object.fromEntries(plan.map((task) => [task.task_id, async () => {
    called.push(task.task_id);
    if (task.task_id === "images") return { status: "images_generating", generated: 2, total: 41, queued: true, next_scene: 3 };
    return { status: "render_queued" };
  }]));
  const result = await runProductionAgentPlan({ plan, step, handlers });
  assert.equal(result.status, "waiting");
  assert.equal(result.waiting_on, "images");
  assert.deepEqual(called, ["character", "character_references", "images"]);
  assert.equal(called.includes("render"), false);
});

test("Master Agent runs specialist handlers as separately checkpointed durable steps", async () => {
  const plan = buildProductionAgentPlan("full");
  const events = [];
  const step = {
    async do(name, options, handler) {
      events.push(["step", name, options.timeout]);
      return handler();
    }
  };
  const handlers = Object.fromEntries(plan.map((task) => [task.task_id, async ({ step: handlerStep } = {}) => {
    events.push(["handler", task.task_id]);
    if (task.task_id === "scene") {
      return handlerStep.do("scene-prompt-1", {}, async () => {
        events.push(["scene-checkpoint", "scene-prompt-1"]);
        return "scene-result";
      });
    }
    return task.task_id + "-result";
  }]));
  const statuses = [];
  const result = await runProductionAgentPlan({
    plan, step, handlers,
    onAgentStatus: async (event) => statuses.push(event.status + ":" + event.agent.id)
  });
  assert.equal(result.status, "completed");
  assert.deepEqual(result.completed, ["character", "scene", "character_references", "voice", "dialogue", "flow", "images", "image_qc", "render"]);
  assert.equal(result.results.render, "render-result");
  const stepNames = events.filter((event) => event[0] === "step").map((event) => event[1]);
  assert.ok(stepNames.includes("agent-character"));
  assert.ok(stepNames.includes("agent-voice"));
  assert.ok(stepNames.includes("agent-dialogue"));
  assert.ok(stepNames.includes("agent-flow"));
  assert.ok(stepNames.includes("agent-image_qc"));
  assert.ok(stepNames.includes("agent-render"));
  assert.ok(stepNames.indexOf("agent-dialogue") > stepNames.indexOf("agent-voice"));
  assert.ok(stepNames.indexOf("agent-flow") > stepNames.indexOf("agent-dialogue"));
  assert.equal(events.some((event) => event[0] === "scene-checkpoint"), true);
  assert.equal(statuses.length, 18);
});

test("pending image checkpoints hold QC/render agents until a later durable resume", async () => {
  const plan = buildProductionAgentPlan("images");
  const called = [];
  const statuses = [];
  const step = { async do(name, options, handler) { return handler(); } };
  const handlers = Object.fromEntries(plan.map((task) => [task.task_id, async () => {
    called.push(task.task_id);
    if (task.task_id === "images") return { status: "images_generating", generated: 35, total: 69, queued: false };
    return { status: "passed" };
  }]));
  const result = await runProductionAgentPlan({ plan, step, handlers,
    onAgentStatus: async (event) => statuses.push(event.status + ":" + event.agent.id) });
  assert.equal(result.status, "waiting");
  assert.equal(result.waiting_on, "images");
  assert.deepEqual(called, ["character", "character_references", "images"]);
  assert.equal(statuses.includes("waiting:image"), true);
  assert.equal(called.includes("render"), false);
});


test("image continuation IDs are stable per parent workflow and distinct across parent retries", () => {
  const first = createImageResumeWorkflowId("project-123", 51, "parent-workflow-a");
  assert.equal(first, createImageResumeWorkflowId("project-123", 51, "parent-workflow-a"));
  assert.notEqual(first, createImageResumeWorkflowId("project-123", 51, "parent-workflow-b"));
  assert.match(first, /^image-resume-project-123-51-parent-workflow-a$/);
  assert.throws(() => createImageResumeWorkflowId("project-123", 51, ""), /parent workflow ID/);
});

test("queued image continuation keeps the workflow waiting on images before QC or render", async () => {
  const plan = buildProductionAgentPlan("images");
  const called = [];
  const step = { async do(name, options, handler) { return handler(); } };
  const handlers = Object.fromEntries(plan.map((task) => [task.task_id, async () => {
    called.push(task.task_id);
    if (task.task_id === "images") return { status: "images_generating", generated: 50, total: 69, queued: true, next_scene: 51 };
    if (task.task_id === "image_qc") return { status: "pending", approved: 50, total: 69 };
    return { status: "passed" };
  }]));
  const result = await runProductionAgentPlan({ plan, step, handlers });
  assert.equal(result.status, "waiting");
  assert.equal(result.waiting_on, "images");
  assert.deepEqual(called, ["character", "character_references", "images"]);
  assert.equal(called.includes("image_qc"), false);
  assert.equal(called.includes("render"), false);
});

test("reused character checkpoint ignores stale in-progress project status and continues", async () => {
  const plan = buildProductionAgentPlan("images");
  const called = [];
  const step = { async do(name, options, handler) { return handler(); } };
  const handlers = Object.fromEntries(plan.map((task) => [task.task_id, async () => {
    called.push(task.task_id);
    if (task.task_id === "character") {
      return { skipped: true, status: "ready", project_status: "images_generating" };
    }
    if (task.task_id === "images") return { status: "images_generating", generated: 35, total: 69 };
    return { status: "passed" };
  }]));
  const result = await runProductionAgentPlan({ plan, step, handlers });
  assert.equal(result.status, "waiting");
  assert.equal(result.waiting_on, "images");
  assert.deepEqual(called, ["character", "character_references", "images"]);
});

test("a failed specialist stops downstream agents and preserves completed checkpoints", async () => {
  const plan = buildProductionAgentPlan("full");
  const called = [];
  const step = { async do(name, options, handler) { return handler(); } };
  const handlers = Object.fromEntries(plan.map((task) => [task.task_id, async () => {
    called.push(task.task_id);
    if (task.task_id === "flow") throw new Error("manifest failure");
    return task.task_id;
  }]));
  await assert.rejects(runProductionAgentPlan({ plan, step, handlers }), /manifest failure/);
  assert.deepEqual(new Set(called), new Set(["character", "voice", "character_references", "scene", "dialogue", "flow"]));
  assert.ok(called.indexOf("dialogue") > called.indexOf("scene"));
  assert.ok(called.indexOf("flow") > called.indexOf("dialogue"));
});

test("agent plan rejects missing handlers and invalid dependency order", async () => {
  const plan = buildProductionAgentPlan("full");
  await assert.rejects(
    runProductionAgentPlan({ plan, step: { do: async (_, __, fn) => fn() }, handlers: {} }),
    /No handler registered/
  );
  const reordered = [plan[2], plan[0], plan[1], ...plan.slice(3)];
  await assert.rejects(
    runProductionAgentPlan({
      plan: reordered,
      step: { do: async (_, __, fn) => fn() },
      handlers: { character: async () => true, character_references: async () => true, scene: async () => true, voice: async () => true, dialogue: async () => true, flow: async () => true, images: async () => true, image_qc: async () => true, render: async () => true }
    }),
    /unmet or out-of-order dependency/
  );
});


test("Flow Agent trusts the saved narration artifact over a stale top-level project status", () => {
  const project = {
    status: "voice_generating",
    voice: { status: "ready", duration_seconds: 94, file_id: "telegram-audio-file" }
  };
  assert.equal(hasCompletedNarration(project), true);
  project.voice.status = "generating";
  assert.equal(hasCompletedNarration(project), false);
  project.voice.status = "ready";
  project.voice.duration_seconds = 0;
  assert.equal(hasCompletedNarration(project), false);
  project.voice.duration_seconds = 94;
  project.voice.file_id = null;
  assert.equal(hasCompletedNarration(project), false);
});

test("Scene Agent only reports complete when every numbered prompt exists", () => {
  const project = { production: {
    target_scene_count: 3,
    scenes: [
      { scene: 1, image_prompt: "one" },
      { scene: 3, image_prompt: "three" },
      { scene: 3, image_prompt: "duplicate three" }
    ]
  } };
  assert.equal(hasCompleteScenePrompts(project), false);
  project.production.scenes.push({ scene: 2, image_prompt: "two" });
  assert.equal(hasCompleteScenePrompts(project), true);
  assert.equal(hasCompleteScenePrompts({ production: {
    target_scene_count: 3,
    scenes: [{ scene: 1, image_prompt: "one" }, { scene: 2 }, { scene: 3, image_prompt: "three" }]
  } }), false);
});

test("Telegram status keeps waiting checkpoint states out of COMPLETED", () => {
  assert.equal(
    classifyProductionProgressState("Image Agent saved its current checkpoint and is waiting for the next durable checkpoint. Downstream agents are held until this stage is ready."),
    "🟡 WAITING"
  );
  assert.equal(classifyProductionProgressState("All scene images are ready and saved."), "🟢 COMPLETED");
  assert.equal(classifyProductionProgressState("Production stopped after an error."), "🔴 NEEDS ATTENTION");
});

test("image continuation IDs require and include the parent workflow identity", () => {
  assert.equal(
    createImageResumeWorkflowId("project-123", 3, "workflow-parent-abc"),
    "image-resume-project-123-3-workflow-parent-abc"
  );
  assert.throws(() => createImageResumeWorkflowId("project-123", 3), /valid project ID, scene number, and parent workflow ID/);
});


test("Master Agent schedules independent ready departments in bounded waves and gates dependents", async () => {
  const plan = [
    { task_id: "alpha", agent: { id: "alpha" }, depends_on: [], retries: {}, timeout: "1 minute" },
    { task_id: "beta", agent: { id: "beta" }, depends_on: [], retries: {}, timeout: "1 minute" },
    { task_id: "final", agent: { id: "final" }, depends_on: ["alpha", "beta"], retries: {}, timeout: "1 minute" }
  ];
  const events = [];
  let active = 0;
  let peak = 0;
  const handlers = {
    alpha: async () => {
      active += 1; peak = Math.max(peak, active);
      events.push("start:alpha");
      await new Promise((resolve) => setTimeout(resolve, 10));
      active -= 1; events.push("done:alpha");
      return "A";
    },
    beta: async () => {
      active += 1; peak = Math.max(peak, active);
      events.push("start:beta");
      await new Promise((resolve) => setTimeout(resolve, 10));
      active -= 1; events.push("done:beta");
      return "B";
    },
    final: async () => {
      events.push("start:final");
      assert.ok(events.includes("done:alpha"));
      assert.ok(events.includes("done:beta"));
      return "C";
    }
  };
  const result = await runProductionAgentPlan({
    plan, step: { async do(_name, _options, handler) { return handler(); } },
    handlers, maxConcurrency: 2
  });
  assert.equal(peak, 2);
  assert.ok(events.indexOf("start:final") > events.indexOf("done:alpha"));
  assert.ok(events.indexOf("start:final") > events.indexOf("done:beta"));
  assert.deepEqual(result.completed, ["alpha", "beta", "final"]);
  assert.deepEqual(result.results, { alpha: "A", beta: "B", final: "C" });
});
