export async function handleImageWorkerRequest(request, env) {
  const url = new URL(request.url);
  if (request.method !== "POST" || url.pathname !== "/generate") {
    return Response.json({ error: "not_found" }, { status: 404 });
  }
  let body;
  try { body = await request.json(); }
  catch { return Response.json({ error: "invalid_json" }, { status: 400 }); }
  const prompt = String(body?.prompt || "").trim();
  if (!prompt || prompt.length > 2048) {
    return Response.json({ error: "invalid_prompt" }, { status: 400 });
  }
  if (!env.AI?.run) {
    return Response.json({ error: "workers_ai_unavailable" }, { status: 503 });
  }
  try {
    const result = await env.AI.run("@cf/black-forest-labs/flux-1-schnell", {
      prompt,
      steps: 4
    });
    if (!result?.image || typeof result.image !== "string") {
      return Response.json({ error: "empty_image_result" }, { status: 502 });
    }
    return Response.json({ image: result.image });
  } catch (error) {
    const detail = String(error?.message || error || "");
    if (/used up (?:your )?daily free allocation|daily free allocation of 10,000|neuron(?:s)?[^\\n]{0,80}(?:limit|exhaust)|error\\s*4006/i.test(detail)) {
      console.warn("Workers AI daily free Neuron allocation exhausted; generation paused.", detail.slice(0, 300));
      return Response.json({
        error: "workers_ai_daily_neuron_limit",
        quota: { limit_neurons_per_day: 10000, reset_policy: "Cloudflare provider daily reset (documented 00:00 UTC)" }
      }, { status: 429 });
    }
    console.error("Image Worker AI generation failed", error);
    return Response.json({ error: "image_generation_failed" }, { status: 502 });
  }
}

export default {
  async fetch(request, env) {
    return handleImageWorkerRequest(request, env);
  }
};
