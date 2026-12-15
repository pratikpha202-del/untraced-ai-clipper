import { generateWithFallback } from "./ai.js";

export function buildReelScriptPrompt({ mode, topic, sourceScript, language, durationSeconds }) {
  const duration = Math.max(15, Math.min(60, Number(durationSeconds) || 30));
  const languageName = String(language || "Marathi");
  const source = String(sourceScript || "").trim();
  const subject = String(topic || "").trim();
  const base = [
    "You are the short-form vertical video scriptwriter for UNTRACED.",
    "Write one original, audience-retaining 9:16 Reel narration in " + languageName + ".",
    "Target duration: " + duration + " seconds. Aim for about " + Math.round(duration * 1.8) + " spoken words; never exceed about " + Math.round(duration * 2.4) + " words.",
    "Start with a specific, compelling hook in the first sentence. No greeting, no channel introduction, no generic 'wait until the end'.",
    "Keep one clear idea and one emotional or informational payoff. Use short natural spoken sentences and pauses.",
    "Do not add headings, scene numbers, camera directions, markdown, quotation marks, or production notes. Return only the spoken narration.",
    "Do not invent facts, statistics, names, quotes, or events. If the source is uncertain, phrase it carefully.",
    "Finish with a natural, short CTA only when it fits the topic. Never add a spoken UNTRACED sign-off."
  ];
  if (mode === "script") {
    base.push("MODE: SCRIPT TO REEL. Adapt the supplied script into a short-form Reel while preserving its central meaning and factual claims. Remove repetition and slow introductions; do not add unsupported facts.");
    base.push("SOURCE SCRIPT:\n" + source);
  } else {
    base.push("MODE: TOPIC TO REEL. Create a fresh short script about this topic, using evergreen knowledge only unless source notes are supplied.");
    base.push("TOPIC: " + subject);
  }
  return base.join("\n\n");
}

export async function generateReelScript(env, input = {}) {
  const mode = input.mode === "script" ? "script" : "topic";
  const prompt = buildReelScriptPrompt({ ...input, mode });
  const duration = Math.max(15, Math.min(60, Number(input.durationSeconds) || 30));
  const minWords = Math.max(18, Math.round(duration * 1.1));
  const generated = await generateWithFallback(env, prompt, {
    minWords,
    maxOutputTokens: Math.max(350, Math.round(duration * 9)),
    jsonMode: false
  });
  const script = String(generated.text || "").trim();
  const words = script.split(/\s+/).filter(Boolean);
  if (words.length < minWords) {
    const error = new Error("The generated Reel script is too short for the selected duration.");
    error.provider = generated.provider;
    error.usage = generated.usage;
    throw error;
  }
  if (words.length > Math.round(duration * 2.8)) {
    const error = new Error("The generated Reel script is too long. Regenerate or choose a longer duration.");
    error.provider = generated.provider;
    error.usage = generated.usage;
    throw error;
  }
  return { script, wordCount: words.length, provider: generated.provider, usage: generated.usage };
}
