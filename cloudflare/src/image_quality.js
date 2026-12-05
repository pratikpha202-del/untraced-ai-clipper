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
  return [
    "Act as the dedicated UNTRACED Image Quality Control Supervisor.",
    "Inspect the supplied image against the scene brief and locked character descriptions.",
    "Check: correct character identity and count; no character/object mixing; face/hair/outfit identity; colour consistency; scene/action/location accuracy; human anatomy; exactly plausible limbs and hands; no extra or missing arms, legs, hands, fingers or body parts; no merged, detached, floating, duplicated or misplaced body parts; natural proportions and pose; no unintended text, watermark or collage.",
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

export async function reviewGeneratedImage(env, imageBytes, scene, characterDescriptions = []) {
  if (!env.GOOGLE_API_KEY) {
    throw new Error("Image QC is fail-closed: GOOGLE_API_KEY is required for visual inspection.");
  }
  const model = String(env.GEMINI_VISION_MODEL || env.GEMINI_TEXT_MODEL || "gemini-3.8-flash");
  const url = new URL(`${GEMINI_API}/${encodeURIComponent(model)}:generateContent`);
  url.searchParams.set("key", env.GOOGLE_API_KEY);
  const response = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      contents: [{
        parts: [
          { text: buildImageQualityPrompt(scene, characterDescriptions) },
          { inlineData: { mimeType: detectImageMimeType(imageBytes), data: encodeBase64(imageBytes) } }
        ]
      }],
      generationConfig: { temperature: 0.1, maxOutputTokens: 700, responseMimeType: "application/json" }
    })
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error("Image QC vision request failed (HTTP " + response.status + "): " + String(body?.error?.message || "provider error").slice(0, 250));
  const output = (body?.candidates?.[0]?.content?.parts || []).map((part) => part.text || "").join("");
  if (!output) throw new Error("Image QC vision model returned an empty response.");
  return parseImageQualityReview(output);
}
