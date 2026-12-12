function isDailyNeuronLimit(error) {
  const detail = String(error?.message || error || "");
  return /used up.*daily free allocation|daily free allocation of 10,000|error\s*4006/i.test(detail);
}

function quotaResponse(provider) {
  return Response.json({
    error: "workers_ai_daily_neuron_limit",
    provider,
    quota: { limit_neurons_per_day: 10000, reset_policy: "Cloudflare provider daily reset (documented 00:00 UTC)" }
  }, { status: 429 });
}

function imageFailure(error, provider = "Cloudflare Workers AI") {
  if (isDailyNeuronLimit(error)) {
    console.warn("Workers AI daily free Neuron allocation exhausted; generation paused.", String(error?.message || error).slice(0, 300));
    return quotaResponse(provider);
  }
  const rawMessage = String(error?.message || error || "Unknown provider failure");
  // Preserve actionable provider diagnostics without returning credentials, long tokens,
  // request payloads, image bytes, or other potentially sensitive values to callers.
  const safeMessage = rawMessage
    .replace(/Bearer\\s+[^\\s,;]+/gi, "Bearer [redacted]")
    .replace(/(?:api[_-]?key|token|secret)\\s*[:=]\\s*[^\\s,;]+/gi, "$1=[redacted]")
    .replace(/[A-Za-z0-9_-]{48,}/g, "[redacted]")
    .slice(0, 240);
  console.error("Image Worker AI generation failed", {
    provider,
    name: String(error?.name || "Error").slice(0, 80),
    code: String(error?.code || "").slice(0, 80),
    message: safeMessage
  });
  return Response.json({
    error: "image_generation_failed",
    provider,
    provider_error: safeMessage,
    provider_code: error?.code == null ? null : String(error.code).slice(0, 80),
    retryable: true
  }, { status: 502, headers: { "cache-control": "no-store" } });
}

function decodeReferenceImage(value, mimeType) {
  if (typeof value !== "string" || !value || value.length > 2_000_000) {
    throw new Error("invalid_reference_image");
  }
  if (mimeType !== "image/png") throw new Error("unsupported_reference_image_type");
  let binary;
  try { binary = atob(value); } catch { throw new Error("invalid_reference_image"); }
  if (binary.length < 24 || binary.length > 1_400_000) throw new Error("invalid_reference_image_size");
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  const signature = [137, 80, 78, 71, 13, 10, 26, 10];
  if (!signature.every((byte, index) => bytes[index] === byte) || String.fromCharCode(...bytes.slice(12, 16)) !== "IHDR") {
    throw new Error("invalid_reference_png");
  }
  const width = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(16);
  const height = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(20);
  if (!width || !height || width >= 512 || height >= 512) {
    throw new Error("reference_image_dimensions_must_be_smaller_than_512x512");
  }
  return new Blob([bytes], { type: "image/png" });
}

function decodeSceneReferenceImage(value, mimeType) {
  if (typeof value !== "string" || !value || value.length > 8_000_000) throw new Error("invalid_scene_reference_image");
  if (!["image/png", "image/jpeg", "image/webp"].includes(mimeType)) throw new Error("unsupported_scene_reference_image_type");
  let binary;
  try { binary = atob(value); } catch { throw new Error("invalid_scene_reference_image"); }
  if (binary.length < 24 || binary.length > 6_000_000) throw new Error("invalid_scene_reference_image_size");
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  const png = mimeType === "image/png" && [137,80,78,71,13,10,26,10].every((byte,index)=>bytes[index]===byte) && String.fromCharCode(...bytes.slice(12,16)) === "IHDR";
  const jpeg = mimeType === "image/jpeg" && bytes[0]===0xff && bytes[1]===0xd8 && bytes[2]===0xff && bytes.at(-2)===0xff && bytes.at(-1)===0xd9;
  const webp = mimeType === "image/webp" && String.fromCharCode(...bytes.slice(0,4))==="RIFF" && String.fromCharCode(...bytes.slice(8,12))==="WEBP";
  if (!png && !jpeg && !webp) throw new Error("scene_reference_image_mime_signature_mismatch");
  return new Blob([bytes], { type: mimeType });
}

function decodeCharacterQcImage(value, mimeType) {
  if (typeof value !== "string" || value.length < 100 || value.length > 2_000_000) {
    throw new Error("invalid_character_qc_contact_sheet");
  }
  if (mimeType !== "image/jpeg") throw new Error("unsupported_character_qc_image_type");
  let binary;
  try { binary = atob(value); } catch { throw new Error("invalid_character_qc_contact_sheet"); }
  if (binary.length < 4 || binary.length > 1_400_000
      || binary.charCodeAt(0) !== 0xff || binary.charCodeAt(1) !== 0xd8
      || binary.charCodeAt(2) !== 0xff || binary.charCodeAt(binary.length - 2) !== 0xff
      || binary.charCodeAt(binary.length - 1) !== 0xd9) {
    throw new Error("invalid_character_qc_jpeg");
  }
  return "data:image/jpeg;base64," + value;
}

async function inspectSceneImage(body, env) {
  const mimeType = String(body.mime_type || "");
  try {
    decodeSceneReferenceImage(body.image_base64, mimeType);
  } catch (error) {
    return Response.json({ error: String(error?.message || "invalid_scene_qc_image") }, { status: 400 });
  }
  const question = String(body.qc_prompt || "").trim();
  if (!question || question.length > 7000) {
    return Response.json({ error: "scene_qc_prompt_required" }, { status: 400 });
  }
  const image = "data:" + mimeType + ";base64," + body.image_base64;
  const result = await env.AI.run("@cf/moondream/moondream3.1-9B-A2B", {
    task: "query",
    image,
    question,
    reasoning: true,
    max_tokens: 1100,
    stream: false
  });
  if (typeof result?.answer !== "string" || !result.answer.trim()) {
    return Response.json({ error: "empty_scene_qc_answer" }, { status: 502 });
  }
  return Response.json({
    answer: result.answer,
    model: "@cf/moondream/moondream3.1-9B-A2B",
    provider: "Cloudflare Workers AI Moondream 3.1"
  }, { headers: { "cache-control": "no-store" } });
}

async function inspectCharacterRig(body, env) {
  let image;
  try {
    image = decodeCharacterQcImage(body.contact_sheet_base64, String(body.mime_type || ""));
  } catch (error) {
    return Response.json({ error: String(error?.message || "invalid_character_qc_image") }, { status: 400 });
  }
  const characterName = String(body.character_name || "").trim().slice(0, 100);
  const identitySummary = String(body.identity_summary || "").trim().slice(0, 1600);
  if (!characterName || !identitySummary) {
    return Response.json({ error: "character_identity_context_required" }, { status: 400 });
  }
  const question = [
    "You are an independent 2D anime character-rig visual quality inspector.",
    "Inspect the supplied contact sheet showing the canonical character reference, assembled rig preview, and all 16 separated rig parts.",
    "Expected locked character identity and appearance:",
    identitySummary,
    "Character: " + characterName,
    "Check exact identity match, face and hair consistency, outfit and palette consistency, anatomy and proportions, joint overlap/alignment, and whether all 16 parts are present and visually usable.",
    "Do not assume a check passes when it is unclear. If any issue is uncertain, return status manual_review.",
    "Return ONLY valid JSON with this schema: {\"status\":\"pass\"|\"manual_review\",\"confidence\":0.0,\"checks\":{\"identity_match\":\"pass\"|\"fail\",\"face_hair_consistency\":\"pass\"|\"fail\",\"outfit_palette_consistency\":\"pass\"|\"fail\",\"anatomy_and_proportions\":\"pass\"|\"fail\",\"joint_alignment\":\"pass\"|\"fail\",\"all_parts_present\":\"pass\"|\"fail\"},\"defects\":[\"specific observed issue\"],\"correction_instructions\":[{\"part\":\"exact affected rig part or whole_pack\",\"instruction\":\"specific visual correction needed\"}]}.",
    "Set status pass, defects [], and correction_instructions [] only when every listed check clearly passes. Otherwise set manual_review, list each observed defect, and give concise actionable correction instructions naming the affected rig part. Confidence must reflect visual certainty."
  ].join("\n");
  // Moondream can transiently return an empty answer under provider load.
  // Retry only this visual-QC inference; never retry a daily quota exhaustion.
  let result = null;
  let lastError = null;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      result = await env.AI.run("@cf/moondream/moondream3.1-9B-A2B", {
        task: "query",
        image,
        question,
        reasoning: true,
        max_tokens: 1100,
        stream: false
      });
      if (typeof result?.answer === "string" && result.answer.trim()) break;
      console.warn("Character rig visual QC returned an empty answer; retrying", { attempt: attempt + 1 });
    } catch (error) {
      if (isDailyNeuronLimit(error)) throw error;
      lastError = error;
      console.warn("Character rig visual QC inference failed; retrying", {
        attempt: attempt + 1,
        detail: String(error?.message || error).slice(0, 180)
      });
    }
    if (attempt < 2) await new Promise((resolve) => setTimeout(resolve, 200 * (attempt + 1)));
  }
  if (typeof result?.answer !== "string" || !result.answer.trim()) {
    if (lastError) throw lastError;
    return Response.json({ error: "empty_character_qc_answer", retryable: true }, { status: 502 });
  }
  return Response.json({
    answer: result.answer,
    model: "@cf/moondream/moondream3.1-9B-A2B",
    provider: "Cloudflare Workers AI Moondream 3.1"
  }, { headers: { "cache-control": "no-store" } });
}

async function generateWithFluxSchnell(prompt, env) {
  return env.AI.run("@cf/black-forest-labs/flux-1-schnell", { prompt, steps: 4 });
}

async function generateWithFluxKlein(prompt, referenceImages, env, dimensions = {}) {
  const form = new FormData();
  form.set("prompt", prompt);
  const width = Number(dimensions.width || 512);
  const height = Number(dimensions.height || 512);
  if (!Number.isInteger(width) || width < 256 || width > 1920 || !Number.isInteger(height) || height < 256 || height > 1920) {
    throw new Error("FLUX.2 Klein dimensions must be integers between 256 and 1920.");
  }
  form.set("width", String(width));
  form.set("height", String(height));
  const images = Array.isArray(referenceImages) ? referenceImages : [referenceImages];
  images.forEach((referenceImage, index) => {
    form.set("input_image_" + index, referenceImage, "character-reference-" + index + ".png");
  });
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
  if (request.method !== "POST" || !["/generate", "/generate-background", "/generate-reference", "/generate-references", "/stylize-scene", "/inspect-character-rig", "/inspect-scene"].includes(url.pathname)) {
    return Response.json({ error: "not_found" }, { status: 404 });
  }
  let body;
  try { body = await request.json(); }
  catch { return Response.json({ error: "invalid_json" }, { status: 400 }); }
  if (!env.AI?.run) {
    return Response.json({ error: "workers_ai_unavailable" }, { status: 503 });
  }

  try {
    if (url.pathname === "/inspect-character-rig") {
      return await inspectCharacterRig(body, env);
    }
    if (url.pathname === "/inspect-scene") {
      return await inspectSceneImage(body, env);
    }
    const prompt = String(body?.prompt || "").trim();
    if (!prompt || prompt.length > 2048) {
      return Response.json({ error: "invalid_prompt" }, { status: 400 });
    }
    let result;
    if (url.pathname === "/generate-background") {
      let backgroundReference = [];
      if (body.background_reference) {
        try {
          backgroundReference = [decodeSceneReferenceImage(
            body.background_reference.image_base64,
            String(body.background_reference.mime_type || "")
          )];
        } catch (error) {
          return Response.json({ error: String(error?.message || "invalid_background_reference") }, { status: 400 });
        }
      }
      result = await generateWithFluxKlein(prompt, backgroundReference, env, { width: 576, height: 1024 });
    } else if (url.pathname === "/generate-references") {
      const supplied = body.reference_images == null ? [] : body.reference_images;
      if (!Array.isArray(supplied) || supplied.length > 4 || (!supplied.length && !body.background_reference)) return Response.json({ error: "one_to_four_character_references_or_background_reference_required" }, { status: 400 });
      const referenceImages = [];
      try {
        for (const item of supplied) referenceImages.push(decodeReferenceImage(item?.image_base64, String(item?.mime_type || "")));
        if (body.background_reference) referenceImages.push(decodeSceneReferenceImage(body.background_reference.image_base64, String(body.background_reference.mime_type || "")));
      } catch (error) {
        return Response.json({ error: String(error?.message || "invalid_character_or_background_reference") }, { status: 400 });
      }
      if (referenceImages.length > 5) return Response.json({ error: "too_many_reference_images" }, { status: 400 });
      result = await generateWithFluxKlein(prompt, referenceImages, env);
    } else if (url.pathname === "/generate-reference" || url.pathname === "/stylize-scene") {
      let referenceImage;
      if (url.pathname === "/stylize-scene") {
        try { referenceImage = decodeSceneReferenceImage(body.reference_image_base64, String(body.reference_mime_type || "")); }
        catch (error) { return Response.json({ error: String(error?.message || "invalid_scene_reference_image") }, { status: 400 }); }
        result = await generateWithFluxKlein(prompt, referenceImage, env);
      } else {
      try {
        referenceImage = decodeReferenceImage(body.reference_image_base64, String(body.reference_mime_type || ""));
      } catch (error) {
        return Response.json({ error: String(error?.message || "invalid_reference_image") }, { status: 400 });
      }
      result = await generateWithFluxKlein(prompt, referenceImage, env);
      }
    } else {
      result = await generateWithFluxSchnell(prompt, env);
    }
    if (!result?.image || typeof result.image !== "string") {
      return Response.json({ error: "empty_image_result" }, { status: 502 });
    }
    return Response.json({ image: result.image });
  } catch (error) {
    return imageFailure(error, ["/inspect-character-rig", "/inspect-scene"].includes(url.pathname)
      ? "Cloudflare Workers AI Moondream 3.1"
      : (url.pathname === "/generate-background" || url.pathname === "/generate-reference" || url.pathname === "/generate-references" || url.pathname === "/stylize-scene")
        ? "Cloudflare Workers AI FLUX.2 Klein 4B"
        : "Cloudflare Workers AI FLUX.1 schnell");
  }
}

export default {
  async fetch(request, env) {
    return handleImageWorkerRequest(request, env);
  }
};
