export async function recordUsage(env, record) {
  try {
    await env.DB.prepare("INSERT INTO usage_events (request_id,user_id,project_id,model,usage_type,status,prompt_tokens,output_tokens,total_tokens,error_code,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)")
      .bind(record.request_id, String(record.user_id), record.project_id || null, record.model || null,
        record.usage_type || "script_generation", record.status, record.prompt_tokens || 0,
        record.output_tokens || 0, record.total_tokens || 0, record.error_code || null,
        record.created_at || new Date().toISOString()).run();
  } catch (error) { console.error("Usage tracking write failed", error); }
}

function number(value) { return Math.max(0, Number(value || 0)); }
function formatMinutes(value) {
  const minutes = Math.max(0, Math.ceil(value));
  if (minutes < 60) return minutes + " min";
  return Math.floor(minutes / 60) + "h " + (minutes % 60) + "m";
}

/**
 * Conservative planning ETA. These are labelled estimates, not promises.
 * The estimate covers only stages for which the saved project exposes
 * countable work. Render/publish ETA remains unknown until a runner reports
 * measured duration; never invent it from video length.
 */
export function buildProjectEta(project) {
  const production = project?.production || {};
  const scenes = Array.isArray(production.scenes) ? production.scenes : [];
  const target = Math.max(0, Number(production.target_scene_count || scenes.length || 0));
  const promptDone = scenes.filter((scene) => Boolean(scene?.image_prompt)).length;
  const imageDone = scenes.filter((scene) => Boolean(scene?.drive_file_id) && scene?.qc?.status === "passed").length;
  const promptMissing = Math.max(0, target - promptDone);
  const imageMissing = Math.max(0, target - imageDone);
  const lines = [];
  let low = 0;
  let high = 0;
  let covered = false;
  if (promptMissing) {
    lines.push("Scene prompts: " + promptMissing + " left (~" + formatMinutes(promptMissing * 0.5) + "–" + formatMinutes(promptMissing * 1.5) + ")");
    low += promptMissing * 0.5; high += promptMissing * 1.5; covered = true;
  }
  if (imageMissing && promptDone > 0) {
    lines.push("QC-passed scene images: " + imageMissing + " left (~" + formatMinutes(imageMissing * 1) + "–" + formatMinutes(imageMissing * 3) + ")");
    low += imageMissing; high += imageMissing * 3; covered = true;
  }
  const renderStatus = String(project?.render?.status || "").toLowerCase();
  const renderComplete = ["delivered_for_approval", "approved", "completed"].includes(renderStatus);
  const renderStarted = ["queued", "rendering", "processing", "uploading"].includes(renderStatus);
  if (!renderComplete) {
    lines.push(renderStarted
      ? "Final render: in progress; ETA will use runner timing when reported"
      : "Final render: not started; ETA not measurable yet");
  }
  if (!covered) {
    return { label: renderComplete ? "Production package delivered" : "Not enough live timing data for a reliable total ETA", lines };
  }
  return {
    label: "Partial stage estimate: " + formatMinutes(low) + "–" + formatMinutes(high) + " (render/publish excluded)",
    lines
  };
}

export async function usageSummary(env, now = new Date(), { includeUsers = true } = {}) {
  const today = now.toISOString().slice(0, 10);
  const month = today.slice(0, 7);
  const [daily, monthly, lifetime, users, providers, imageUsage, providerHealth] = await Promise.all([
    env.DB.prepare("SELECT COUNT(*) AS calls,COALESCE(SUM(prompt_tokens),0) AS input_tokens,COALESCE(SUM(output_tokens),0) AS output_tokens,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE substr(created_at,1,10)=? AND status='success'").bind(today).first(),
    env.DB.prepare("SELECT COUNT(*) AS calls,COALESCE(SUM(prompt_tokens),0) AS input_tokens,COALESCE(SUM(output_tokens),0) AS output_tokens,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE substr(created_at,1,7)=? AND status='success'").bind(month).first(),
    env.DB.prepare("SELECT COUNT(*) AS calls,COALESCE(SUM(prompt_tokens),0) AS input_tokens,COALESCE(SUM(output_tokens),0) AS output_tokens,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE status='success'").first(),
    env.DB.prepare("SELECT user_id,COUNT(*) AS calls,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE status='success' GROUP BY user_id ORDER BY total_tokens DESC LIMIT 20").all(),
    env.DB.prepare("SELECT model,status,COUNT(*) AS calls,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE substr(created_at,1,10)=? AND usage_type IN ('provider_attempt','tts') GROUP BY model,status ORDER BY calls DESC").bind(today).all(),
    env.DB.prepare("SELECT image_count FROM ai_image_daily_usage WHERE usage_date=?").bind(today).first(),
    env.DB.prepare("SELECT provider,last_status,last_error,cooldown_until,updated_at FROM ai_provider_health ORDER BY provider").all()
  ]);
  const fmt = (r) => "Calls: " + (r?.calls || 0) + " | Input: " + (r?.input_tokens || 0) + " | Output: " + (r?.output_tokens || 0) + " | Total: " + (r?.total_tokens || 0) + " tokens";
  const userLines = includeUsers ? ((users?.results || []).map((r) => "• " + r.user_id + ": " + r.calls + " calls, " + r.total_tokens + " tokens").join("\n") || "No usage recorded yet.") : "Hidden in project reports.";
  const providerLines = (providers?.results || []).map((r) =>
    "• " + (r.model || "unknown provider") + " — " + r.status + ": " + r.calls + " calls, " + (r.total_tokens || 0) + " tokens"
  ).join("\n") || "No provider call breakdown recorded today.";
  const healthLines = (providerHealth?.results || []).map((r) => {
    const cooldown = r.cooldown_until && Date.parse(r.cooldown_until) > now.getTime() ? " | cooldown until " + r.cooldown_until : "";
    const error = r.last_error ? " | last error: " + String(r.last_error).slice(0, 160) : "";
    return "• " + r.provider + ": " + (r.last_status || "unknown") + cooldown + error;
  }).join("\n") || "No provider health records.";
  const images = number(imageUsage?.image_count);
  const reset = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1)).toISOString();
  return [
    "UNTRACED DAILY RESOURCE REPORT",
    "",
    "AI text usage today (" + today + ")",
    fmt(daily),
    "Provider/model calls (recorded today):",
    providerLines,
    "",
    "Image generation safety budget: " + images + "/100 requests used (application cap; not Neuron count)",
    "Workers AI Neurons: exact consumed/remaining balance is not exposed to this Worker. Reported only when provider returns an explicit quota-exhausted error.",
    "Cloudflare daily reset reference: 00:00 UTC (" + reset + ")",
    "",
    "Provider health / cooldowns:",
    healthLines,
    "",
    "This month (" + month + ")",
    fmt(monthly),
    "",
    "All time",
    fmt(lifetime),
    "",
    "User breakdown",
    userLines,
    "",
    "Coverage note: configured text-provider attempts and Gemini TTS calls are tracked here; image calls are counted separately. Exact provider quotas and Neuron balances remain available only when the provider exposes them."
  ].join("\n");
}
