export function parseStoryRequest(input) {
  const value = String(input || "").trim().replace(/^\/(?:story|script)(?:@\w+)?\s*/i, "");
  const parts = value.split("|").map((part) => part.trim());
  const topic = parts[0] || "";
  if (!topic) throw new Error("Topic missing. Example: /story The haunted room | English | 5-7");
  const languages = { english: "English", hindi: "Hindi", marathi: "Marathi" };
  const language = languages[(parts[1] || "English").toLowerCase()] || "English";
  const ranges = { "2-3": [2, 3], "5-7": [5, 7], "7-15": [7, 15] };
  const requested = (parts[2] || "5-7").replace(/\s/g, "");
  const legacy = Number.parseInt(requested, 10);
  const fixed = Math.min(15, Math.max(2, Number.isFinite(legacy) ? legacy : 6));
  const durationRange = ranges[requested] || [fixed, fixed];
  const minutes = (durationRange[0] + durationRange[1]) / 2;
  const durationLabel = durationRange[0] === durationRange[1] ? String(durationRange[0]) : String(durationRange[0]) + "-" + String(durationRange[1]);
  return { topic, language, minutes, durationRange, durationLabel };
}
export function slugify(value) {
  return String(value).trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "untitled-project";
}
export function createProjectManifest(topic, now = new Date()) {
  const stamp = now.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  const uniqueSuffix = globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID().slice(0, 8) : Math.random().toString(36).slice(2, 10);
  const projectId = `${stamp}-${slugify(topic)}-${uniqueSuffix}`;
  const sceneCount = 70;
  const scenes = Array.from({ length: sceneCount }, (_, index) => {
    const number = index + 1;
    return {
      scene: number,
      filename: `scene_${String(number).padStart(3, "0")}.png`,
      prompt: `Create a cinematic 2D illustrated scene for a YouTube documentary about: ${topic}. Scene ${number} of ${sceneCount}. Maintain one consistent visual art direction, coherent character design, detailed environment, clean composition, no text, no logos. 16:9 landscape image.`,
      status: "waiting_for_google_flow_export"
    };
  });
  return {
    project_id: projectId, topic, created_at: now.toISOString(), status: "assets_pending",
    fixed_providers: {
      images: "Google Flow via local connector (download + R2 upload)",
      voice: "Google AI Studio / Gemini TTS API"
    },
    scenes
  };
}
export function splitMessage(text, maxLength = 3500) {
  let rest = String(text || "");
  if (!rest) return [" "];
  const chunks = [];
  while (rest.length > maxLength) {
    let cut = rest.lastIndexOf("\n", maxLength);
    if (cut < Math.floor(maxLength * 0.55)) cut = rest.lastIndexOf(" ", maxLength);
    if (cut < Math.floor(maxLength * 0.55)) cut = maxLength;
    chunks.push(rest.slice(0, cut));
    rest = rest.slice(cut).trimStart();
  }
  if (rest) chunks.push(rest);
  return chunks;
}
export function buildScriptPrompt(topic, language, minutes, durationLabel = String(minutes)) {
  const words = Math.round(minutes * 135);
  return "Write a complete, original YouTube narration script about: " + topic +
    "\nLanguage: " + language + ". Style: engaging documentary." +
    "\nTarget duration: " + durationLabel + " minutes, approximately " + words + " spoken words." +
    "\nOutput ONLY the narration, with a compelling opening hook, clear story progression," +
    "\nnatural transitions, useful factual context, and a satisfying ending with a subtle" +
    "\nsubscribe call-to-action. Do not include camera directions, markdown tables," +
    "\ntimestamps, unsupported statistics, invented quotations, or claims presented as" +
    "\nfacts without qualification. Keep it natural to speak aloud. Use paragraph breaks" +
    "\nbetween scenes. Avoid repetitive filler. Aim for the requested length.";
}
