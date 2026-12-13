export function parseCommentaryCommand(text) {
  const match = String(text || "").trim().match(/^\/(news|deep)(?:@\w+)?(?:\s+([\s\S]*))?$/i);
  if (!match) return null;
  const mode = match[1].toLowerCase();
  const raw = String(match[2] || "").trim();
  const parts = raw.split("|").map((part) => part.trim()).filter(Boolean);
  const topic = parts.shift() || "";
  const languageCandidate = parts.length ? parts[parts.length - 1].toLowerCase() : "";
  const language = ["marathi", "hindi", "english"].includes(languageCandidate)
    ? parts.pop().replace(/^./, (char) => char.toUpperCase())
    : "Marathi";
  const sourceNotes = parts.join(" | ");
  if (!topic) {
    return {
      mode, topic: "", language, sourceNotes,
      durationSeconds: mode === "news" ? 40 : 180,
      error: mode === "news"
        ? "Usage: /news topic or match | verified stats/source notes | Marathi"
        : "Usage: /deep topic | verified stats/source notes | Marathi"
    };
  }
  return {
    mode, topic, language, sourceNotes,
    durationSeconds: mode === "news" ? 40 : 180,
    error: null
  };
}

export function buildCommentaryPrompt(request) {
  const isNews = request.mode === "news";
  const target = isNews ? "35–45 seconds (about 85–105 spoken words)" : "2–4 minutes (about 300–520 spoken words)";
  const suppliedEvidence = request.sourceNotes
    ? "\nUSER-SUPPLIED FACTS / SOURCE NOTES (use carefully; do not add unsupported stats):\n" + request.sourceNotes
    : "\nNo verified stats or source notes were supplied. Do not invent scores, player stats, dates, quotes, injuries, rankings or breaking-news claims. Keep factual claims general and clearly qualify uncertainty.";
  return [
    "You are the UNTRACED faceless cricket and news commentary script editor.",
    "Create an original, high-retention spoken script in " + request.language + ".",
    "Topic: " + request.topic,
    "Format: " + (isNews ? "vertical Shorts/Reels commentary" : "YouTube deep-dive commentary"),
    "Target duration: " + target + ".",
    "Open with a specific pattern-interrupt hook in the first sentence; no greetings or generic introductions.",
    isNews
      ? "Make the first 2.5 seconds punchy. Use one clear angle, concise context, one useful insight and a memorable close. Keep the narration within the target length."
      : "Build a clear argument: hook, verified context, key developments, analysis, counterpoint/uncertainty and a concise conclusion. Avoid padding.",
    "Use short speakable sentences and natural energetic delivery. No fake controversy, false certainty, fabricated quotes or clickbait that the facts do not support.",
    "Do not claim a match is live or a result is final unless that is explicitly supported by supplied notes.",
    "Output ONLY the narration text. Do not include headings, timestamps, camera directions, subtitle instructions, visual prompts, sound effects, markdown or a subscribe CTA.",
    suppliedEvidence
  ].join("\n");
}

export function validateCommentaryScript(script, mode) {
  const words = String(script || "").trim().split(/\s+/).filter(Boolean).length;
  const minimum = mode === "news" ? 50 : 220;
  const maximum = mode === "news" ? 140 : 700;
  if (words < minimum || words > maximum) {
    throw new Error("Commentary script length is outside the " + mode + " target (" + words + " words; expected " + minimum + "–" + maximum + ").");
  }
  return { words, durationSeconds: mode === "news" ? 40 : 180 };
}
