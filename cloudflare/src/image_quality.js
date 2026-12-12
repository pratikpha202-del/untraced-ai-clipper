const GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models";

function encodeBase64(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

export function detectImageMimeType(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 12) {
    throw new Error("Image QC received an empty or truncated image.");
  }
  const starts = (...values) => values.every((value, index) => bytes[index] === value);
  if (starts(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)) return "image/png";
  if (starts(0xff, 0xd8, 0xff)) return "image/jpeg";
  if (starts(0x52, 0x49, 0x46, 0x46) && bytes[8] === 0x57 && bytes[9] === 0x45 && bytes[10] === 0x42 && bytes[11] === 0x50) return "image/webp";
  throw new Error("Image QC supports PNG, JPEG and WEBP image bytes only.");
}

export function buildImageQualityPrompt(scene, characterDescriptions = []) {
  if (scene?.image_role === "background_only") {
    return [
      "Act as the dedicated UNTRACED environment-background Quality Control Supervisor.",
      "Inspect this image as a background plate only. No character is expected in this image.",
      "Check environment/location accuracy, coherent architecture and perspective, foreground/midground/background depth, lighting, composition space for later character compositing, clean edges, and absence of unintended text, logos or watermarks.",
      "Reject any visible person, human, student, teacher, guru, face, body, character, crowd, human silhouette, portrait, or human reflection. Do not penalize the image for having no characters.",
      "The art direction must be premium hand-drawn 2D anime environment art with painterly backgrounds, intentional linework and coherent cel-shaded lighting. Reject photorealism, 3D CGI, flat clip-art/vector cutouts, unfinished sketches, text and watermarks.",
      "Return ONLY JSON with keys: pass (boolean), issues (array of short strings), correction_prompt (string; empty when pass=true), confidence (number 0..1).",
      "Scene " + String(scene?.scene ?? "") + ": " + String(scene?.background_description || scene?.environment_description || scene?.image_prompt || scene?.prompt || ""),
      "Location: " + String(scene?.location || "")
    ].join("\\n").slice(0, 7000);
  }
  return [
    "Act as the dedicated UNTRACED Image Quality Control Supervisor.",
    "Inspect the supplied image against the scene brief and locked character descriptions.",
    "Check: correct character identity and count; no character/object mixing; face/hair/outfit identity; colour consistency; scene/action/location accuracy; human anatomy; exactly plausible limbs and hands; no extra or missing arms, legs, hands, fingers or body parts; no merged, detached, floating, duplicated or misplaced body parts; natural proportions and pose; no unintended text, watermark or collage.",
    "Mandatory art-direction gate: the image must read as premium hand-drawn 2D anime key art with intentional linework, coherent cel shading and illustrated painted backgrounds. Reject photorealism, 3D CGI/rendered characters, plastic materials, flat clip-art/vector cutouts, chibi drift, mixed art styles, unfinished sketch output, text and watermarks. The approved scene image is a 2D visual reference/keyframe, not permission to use a static slideshow as the final animation.",
    "Be conservative: if a visible anatomy/identity defect is uncertain, mark pass=false and explain it. Do not approve merely because the image is attractive.",
    "Return ONLY JSON with keys: pass (boolean), issues (array of short strings), correction_prompt (string with targeted instructions; empty when pass=true), confidence (number 0..1).",
    "Scene " + String(scene?.scene ?? "") + ": " + String(scene?.image_prompt || scene?.prompt || ""),
    "Location: " + String(scene?.location || ""),
    "Locked character references: " + characterDescriptions.join(" | ")
  ].join("\n").slice(0, 7000);
}

export function parseImageQualityReview(value) {
  let text = String(value || "").trim();
  text = text.replace(/^\`\`\`(?:json)?\s*/i, "").replace(/\s*\`\`\`$/, "");
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start < 0 || end <= start) throw new Error("Image QC returned invalid JSON.");
  const parsed = JSON.parse(text.slice(start, end + 1));
  if (typeof parsed.pass !== "boolean") throw new Error("Image QC response is missing a boolean pass value.");
  const issues = Array.isArray(parsed.issues) ? parsed.issues.map((item) => String(item).slice(0, 240)).slice(0, 12) : [];
  const correctionPrompt = String(parsed.correction_prompt || "").slice(0, 1200);
  const confidence = Number(parsed.confidence);
  if (!Number.isFinite(confidence) || confidence < 0.75) issues.push("QC confidence is below the required 0.75 threshold; recheck anatomy, character identity and scene details.");
  return {
    pass: parsed.pass && issues.length === 0 && Number.isFinite(confidence) && confidence >= 0.75,
    issues,
    correction_prompt: correctionPrompt,
    confidence: Number.isFinite(confidence) ? Math.max(0, Math.min(1, confidence)) : 0
  };
}

export function isRetryableVisionStatus(status) {
  return [408, 425, 429, 500, 502, 503, 504, 524].includes(Number(status));
}

function retryDelayFromHeaders(response, attempt, baseDelayMs) {
  const retryAfter = Number(response?.headers?.get?.("retry-after"));
  if (Number.isFinite(retryAfter) && retryAfter > 0) return Math.min(15000, retryAfter * 1000);
  return Math.min(8000, baseDelayMs * (2 ** (attempt - 1)));
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function imageDimensions(bytes, mimeType) {
  if (mimeType === "image/png") {
    if (bytes.byteLength < 24 || String.fromCharCode(...bytes.slice(12, 16)) !== "IHDR") return null;
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    return { width: view.getUint32(16), height: view.getUint32(20) };
  }
  if (mimeType === "image/jpeg") {
    let offset = 2;
    while (offset + 9 < bytes.length) {
      if (bytes[offset] !== 0xff) { offset += 1; continue; }
      const marker = bytes[offset + 1];
      if (marker === 0xd8 || marker === 0xd9 || (marker >= 0xd0 && marker <= 0xd7)) { offset += 2; continue; }
      const length = (bytes[offset + 2] << 8) | bytes[offset + 3];
      if (length < 2 || offset + 2 + length > bytes.length) return null;
      if ([0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf].includes(marker)) {
        return { height: (bytes[offset + 5] << 8) | bytes[offset + 6], width: (bytes[offset + 7] << 8) | bytes[offset + 8] };
      }
      offset += 2 + length;
    }
  }
  if (mimeType === "image/webp" && bytes.byteLength >= 30
      && String.fromCharCode(...bytes.slice(12, 16)) === "VP8X") {
    const read24 = (at) => bytes[at] | (bytes[at + 1] << 8) | (bytes[at + 2] << 16);
    return { width: read24(24) + 1, height: read24(27) + 1 };
  }
  return null;
}

export function buildStructuralImageReview(imageBytes) {
  const mimeType = detectImageMimeType(imageBytes);
  if (imageBytes.byteLength < 8192) throw new Error("Structural Image QC rejected an unusually small or truncated image.");
  const dimensions = imageDimensions(imageBytes, mimeType);
  if (!dimensions || dimensions.width < 320 || dimensions.height < 320
      || dimensions.width > 4096 || dimensions.height > 4096) {
    throw new Error("Structural Image QC could not verify acceptable image dimensions.");
  }
  return {
    pass: true,
    issues: [],
    correction_prompt: "",
    confidence: 0.75,
    review_mode: "structural_only",
    visual_review_skipped: true
  };
}

function isQuotaExhaustion(error) {
  return Number(error?.httpStatus || error?.status || 0) === 429
    && /quota|resource exhausted|rate.?limit|limit reached|exceeded/i.test(String(error?.message || ""));
}

export async function reviewGeneratedImage(env, imageBytes, scene, characterDescriptions = []) {
  // Preview-first mode keeps structural image validation but defers visual QC.
  // Set PREVIEW_FIRST_QC_DEFERRED=false to restore the independent visual gate.
  const structural = buildStructuralImageReview(imageBytes);
  if (env?.PREVIEW_FIRST_QC_DEFERRED !== "false") return structural;
  if (!env?.IMAGE_WORKER?.fetch) {
    const error = new Error("Independent scene visual QC is unavailable: IMAGE_WORKER binding is missing.");
    error.code = "SCENE_VISUAL_QC_UNAVAILABLE";
    error.status = 503;
    throw error;
  }
  const mimeType = detectImageMimeType(imageBytes);
  const response = await env.IMAGE_WORKER.fetch("https://image-worker/inspect-scene", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      image_base64: encodeBase64(imageBytes),
      mime_type: mimeType,
      qc_prompt: buildImageQualityPrompt(scene, characterDescriptions)
    })
  });
  let payload;
  try { payload = await response.json(); }
  catch {
    const error = new Error("Independent scene visual QC returned an unreadable response.");
    error.status = response.status || 502;
    error.retryable = isRetryableVisionStatus(error.status);
    throw error;
  }
  if (!response.ok || typeof payload?.answer !== "string" || !payload.answer.trim()) {
    const error = new Error("Independent scene visual QC failed: " + String(payload?.error || response.status));
    error.status = response.status || 502;
    error.retryable = isRetryableVisionStatus(error.status) || payload?.retryable === true;
    throw error;
  }
  const review = parseImageQualityReview(payload.answer);
  return {
    ...review,
    review_mode: "vision_ai",
    visual_review_skipped: false,
    model: String(payload.model || "unknown"),
    provider: String(payload.provider || "independent_vision_worker")
  };
}
