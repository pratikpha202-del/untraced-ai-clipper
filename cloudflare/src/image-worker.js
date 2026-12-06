function isDailyNeuronLimit(error) {
  const detail = String(error?.message || error || "");
  return /used up.*daily free allocation|daily free allocation of 10,000|error\\s*4006/i.test(detail);
}

function quotaResponse() {
  return Response.json({
    error: "workers_ai_daily_neuron_limit",
    quota: { limit_neurons_per_day: 10000, reset_policy: "Cloudflare provider daily reset (documented 00:00 UTC)" }
  }, { status: 429 });
}

function imageFailure(error) {
  if (isDailyNeuronLimit(error)) {
    console.warn("Workers AI daily free Neuron allocation exhausted; generation paused.", String(error?.message || error).slice(0, 300));
    return quotaResponse();
  }
  console.error("Image Worker AI generation failed", error);
  return Response.json({ error: "image_generation_failed" }, { status: 502 });
}

function decodeReferenceImage(value, mimeType) {
  if (typeof value !== "string" || !value || value.length > 2_000_000) {
    throw new Error("invalid_reference_image");
  }
  if (!["image/png", "image/jpeg", "image/webp"].includes(mimeType)) {
    throw new Error("unsupported_reference_image_type");
  }
  let binary;
  try { binary = atob(value); } catch { throw new Error("invalid_reference_image"); }
  if (!binary.length || binary.length > 1_400_000) throw new Error("invalid_reference_image_size");
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return new Blob([bytes], { type: mimeType });
}

async function generateWithFluxSchnell(prompt, env) {
  return env.AI.run("@cf/black-forest-labs/flux-1-schnell", { prompt, steps: 4 });
}

async function generateWithFluxKlein(prompt, referenceImage, env) {
  const form = new FormData();
  form.set("prompt", prompt);
  form.set("width", "512");
  form.set("height", "512");
  form.set("input_image_0", referenceImage, "character-reference");
  const request = new Request("https://workers-ai-reference-input/", { method: "POST", body: form });
  return env.AI.run("@cf/black-forest-labs/flux-2-klein-4b", {
    multipart: {
      body: request.body,
      contentType: request.headers.get("content-type")
    }
  });
}

export async function handleImageWorkerRequest(request, env) {
  const url = new URL(request.url);
  if (request.method !== "POST" || !["/generate", "/generate-reference"].includes(url.pathname)) {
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
    let result;
    if (url.pathname === "/generate-reference") {
      let referenceImage;
      try {
        referenceImage = decodeReferenceImage(body.reference_image_base64, String(body.reference_mime_type || ""));
      } catch (error) {
        return Response.json({ error: String(error?.message || "invalid_reference_image") }, { status: 400 });
      }
      result = await generateWithFluxKlein(prompt, referenceImage, env);
    } else {
      result = await generateWithFluxSchnell(prompt, env);
    }
    if (!result?.image || typeof result.image !== "string") {
      return Response.json({ error: "empty_image_result" }, { status: 502 });
    }
    return Response.json({ image: result.image });
  } catch (error) {
    return imageFailure(error);
  }
}

export default {
  async fetch(request, env) {
    return handleImageWorkerRequest(request, env);
  }
};
