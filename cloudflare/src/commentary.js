export function parseCommentaryCommand(text) {
  const match = String(text || "").trim().match(/^\/(news|deep)(?:@\w+)?(?:\s+([\s\S]*))?$/i);
  if (!match) return null;
  const mode = match[1].toLowerCase();
  const raw = String(match[2] || "").trim();
  const parts = raw.split("|").map((part) => part.trim()).filter(Boolean);
  const topic = parts.shift() || "";
  const languageCandidate = parts.length ? parts[parts.length - 1].toLowerCase() : "";
  if (["marathi", "hindi", "english"].includes(languageCandidate)) parts.pop();
  const sourceNotes = parts.join(" | ");
  if (!topic) {
    return {
      mode, topic: "", language: null, sourceNotes,
      durationSeconds: null,
      error: mode === "news"
        ? "Usage: /news topic or match | optional verified stats/source notes"
        : "Usage: /deep topic | optional verified stats/source notes"
    };
  }
  return {
    mode, topic, language: null, sourceNotes,
    durationSeconds: null,
    error: null
  };
}

export function buildCommentaryPrompt(request) {
  const isNews = request.mode === "news";
  const seconds = Math.max(15, Number(request.durationSeconds || (isNews ? 40 : 180)));
  const target = isNews
    ? seconds + " seconds (about " + Math.round(seconds * 2.3 * 0.85) + "–" + Math.round(seconds * 2.3 * 1.15) + " spoken words)"
    : Math.round(seconds / 60) + " minutes (about " + Math.round(seconds * 2.3 * 0.85) + "–" + Math.round(seconds * 2.3 * 1.15) + " spoken words)";
  const suppliedEvidence = request.sourceNotes
    ? "\nUSER-SUPPLIED FACTS / SOURCE NOTES (use carefully; do not add unsupported stats):\n" + request.sourceNotes
    : "\nNo verified stats or source notes were supplied. Do not invent scores, player stats, dates, quotes, injuries, rankings or breaking-news claims. Keep factual claims general and clearly qualify uncertainty.";
  return [
    "You are the UNTRACED faceless multi-category news commentary script editor covering India and world affairs, Maharashtra/local news, politics, technology, business, crime, science and sports.",
    "Create an original, high-retention spoken script in " + request.language + ".",
    "Topic: " + request.topic,
    "Format: " + (isNews ? "vertical Shorts/Reels commentary" : "YouTube deep-dive commentary"),
    "Target duration: " + target + ".",
    "MANDATORY FOR EVERY COMMENTARY VIDEO: silently draft 3 distinct topic-specific hook options and choose the strongest truthful one; never print the alternatives. The first 3–5 seconds must deliver a strong spoken hook that stops scrolling. Use a verified surprising fact, sharp contrast, high-stakes question or intriguing moment; build curiosity without fabricated claims, misleading clickbait or revealing the full payoff immediately. No greeting, generic intro or slow setup.",
    "RETENTION BEATS: Do not rely on the hook alone. For Reels, use a fast sequence of hook → essential context → meaningful development or reveal → clear payoff; introduce a new useful detail, consequence, contrast or visualizable moment every few seconds. For deep dives, use a sequence of evidence, stakes, analysis, counterpoint and resolution, with a meaningful curiosity loop or new insight about every 20–40 seconds. Open specific questions and resolve them; never add empty teasers.",
    "NO DROP-OFF FILLER: Every sentence must advance the story, clarify verified context, explain why it matters, deepen a relevant emotion or deliver a payoff. Remove repetition, generic transitions and irrelevant background. Match pacing to the category; never force mystery or sensationalism into straight news.",
    "TRUTHFUL PAYOFF: The ending must answer the opening promise or deliver a useful takeaway. Do not exaggerate, manufacture suspense, invent a twist or withhold a simple answer just to increase watch time.",
    isNews
      ? "Make the first 3–5 seconds especially punchy. Use one clear angle, concise context, one useful insight and a memorable close. Keep the narration within the target length."
      : "Build a clear argument: hook, verified context, key developments, analysis, counterpoint/uncertainty and a concise conclusion. Avoid padding.",
    "Use short speakable sentences and natural energetic delivery. No fake controversy, false certainty, fabricated quotes or clickbait that the facts do not support.",
    "Do not claim a match is live or a result is final unless that is explicitly supported by supplied notes.",
    "MANDATORY SPOKEN END CTA: Finish with a concise, natural CTA that is actually included in the narration and therefore spoken by the same narrator TTS voice (never visual-only). For YouTube long videos say Like, Subscribe and turn on notifications; for YouTube Shorts say Like and Subscribe; for Instagram/Facebook Reels say Follow, Like and Share; for Facebook teasers say Follow and watch the full story on YouTube. Localize naturally into the requested language. Put it after the final takeaway, never before the story payoff. Never say UNTRACED or add a spoken channel-name sign-off.",
    "Output ONLY the narration text. Do not include headings, timestamps, camera directions, subtitle instructions, visual prompts, sound effects or markdown.",
    suppliedEvidence
  ].join("\n");
}

export function validateCommentaryScript(script, mode, durationSeconds) {
  const words = String(script || "").trim().split(/\s+/).filter(Boolean).length;
  const seconds = Math.max(15, Number(durationSeconds || (mode === "news" ? 40 : 180)));
  const minimum = Math.max(30, Math.floor(seconds * 2.3 * 0.6));
  const maximum = Math.ceil(seconds * 2.3 * 1.5);
  if (words < minimum || words > maximum) {
    throw new Error("Commentary script length is outside the " + mode + " target (" + words + " words; expected " + minimum + "–" + maximum + ").");
  }
  return { words, durationSeconds: seconds };
}
