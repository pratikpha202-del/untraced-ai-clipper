export function collectProjectErrors(project) {
  if (!project) return [];
  const found = [];
  const add = (stage, value) => {
    if (!value) return;
    const message = typeof value === "string"
      ? value
      : String(value.message || value.error || value.reason || JSON.stringify(value));
    if (!message || message === "{}") return;
    if (!found.some((item) => item.stage === stage && item.message === message)) {
      found.push({ stage, message: message.slice(0, 700) });
    }
  };
  add(project.last_production_error?.stage || "Production", project.last_production_error);
  add("Production", project.production?.last_error);
  add("Character Agent", project.production?.character_asset_generation?.last_error);
  add("Narration", project.voice?.error);
  if (String(project.render?.status || "").toLowerCase().includes("fail")) {
    add("Video render", project.render?.error || project.render?.last_error || "Render failed without a saved reason");
  }
  const scenes = Array.isArray(project.production?.scenes) ? project.production.scenes : [];
  for (const scene of scenes) {
    const label = "Scene " + String(scene?.scene || scene?.scene_number || "?");
    add(label, scene?.last_error || scene?.error || scene?.qc?.error);
    if (String(scene?.qc?.status || "").toLowerCase() === "failed" && !scene?.qc?.error) {
      add(label, "Image QC failed");
    }
    if (found.length >= 12) break;
  }
  return found.slice(0, 12);
}

export function buildDiagnostics({ project, dbOk, dbError = "", env = {}, now = Date.now(), detailed = false, studioSummary = null }) {
  const lines = [
    "🩺 UNTRACED BOT HEALTH",
    "Webhook: responding",
    "D1 database: " + (dbOk ? "✅ connected" : "🔴 unavailable" + (dbError ? " — " + dbError : "")),
    "Telegram configuration: " + (env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_ALLOWED_USER_IDS ? "✅ present" : "🔴 missing"),
    "GitHub workflow dispatch: " + (env.GITHUB_ACTIONS_TOKEN ? "✅ token configured" : "🟠 token missing"),
    "AI providers: " + ([env.GOOGLE_API_KEY, env.GROQ_API_KEY, env.OPENROUTER_API_KEY, env.SAMBANOVA_API_KEY].filter(Boolean).length) + "/4 configured",
    "Render runner: " + (env.GITHUB_ACTIONS_TOKEN ? "✅ GitHub Actions event-driven runner" : "🟠 dispatch token missing")
  ];
  if (detailed && studioSummary) {
    lines.push("", "Studio registry:");
    const registry = Array.isArray(studioSummary.registry) ? studioSummary.registry : [];
    if (!registry.length) lines.push("• No registered Studio projects.");
    for (const item of registry) {
      lines.push("• " + String(item.studio_type || "unknown").toUpperCase() + ": " +
        Number(item.count || 0) + " project(s) [" + String(item.status || "unknown") + "]");
    }
    lines.push("Active queue jobs: " + Number(studioSummary.queueCount || 0));
    lines.push("News/Deep records: " + Number(studioSummary.commentaryCount || 0));
    lines.push("Reels records: " + Number(studioSummary.reelCount || 0));
    for (const issue of (studioSummary.lookupErrors || [])) lines.push("⚠️ " + String(issue));
  }
  if (!project) {
    lines.push("", "Story project: " + (dbOk ? "No saved project found for this Telegram account." : "Not checked because D1 is unavailable."));
    if (detailed) lines.push("Checkpoint detail: unavailable because there is no saved Story project.");
    return lines.join("\n");
  }
  const saved = project.telegram_status || {};
  const production = project.production || {};
  const scenes = Array.isArray(production.scenes) ? production.scenes : [];
  const target = Number(production.target_scene_count || scenes.length || 0);
  const prompts = scenes.filter((scene) => Boolean(scene?.image_prompt)).length;
  const images = scenes.filter((scene) => Boolean(scene?.drive_file_id) && ["passed", "deferred"].includes(String(scene?.qc?.status || ""))).length;
  const updated = Date.parse(String(saved.updated_at || ""));
  const ageMinutes = Number.isFinite(updated) ? Math.max(0, Math.floor((now - updated) / 60000)) : null;
  lines.push(
    "",
    "Project: " + String(project.topic || project.project_id),
    "Project stage: " + String(project.status || "unknown"),
    "Scene prompts: " + prompts + "/" + target,
    "QC-ready Drive images (passed/deferred): " + images + "/" + target,
    "Render: " + String(project.render?.status || "not queued"),
    "Last heartbeat: " + (ageMinutes === null ? "not recorded" : ageMinutes + " minutes ago")
  );
  if (ageMinutes !== null && ageMinutes > 10) lines.push("⚠️ Stale progress heartbeat — this does not prove an agent is still running.");
  const errors = collectProjectErrors(project);
  lines.push("", "Saved errors: " + errors.length);
  if (detailed && errors.length) {
    for (const item of errors.slice(0, 8)) lines.push("• [" + item.stage + "] " + item.message);
  }
  if (detailed) {
    lines.push("", "Recovery: /produce resumes supported saved checkpoints. Do not restart or reset the project.");
  }
  return lines.join("\n");
}
