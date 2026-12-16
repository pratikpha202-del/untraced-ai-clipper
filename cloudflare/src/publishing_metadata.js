export const PLATFORM_METADATA = [
  { key: "youtube_shorts", label: "YouTube Shorts", video: "9:16" },
  { key: "youtube_long", label: "YouTube Long Video", video: "16:9" },
  { key: "instagram_reels", label: "Instagram Reels", video: "9:16" },
  { key: "facebook_reels", label: "Facebook Reels", video: "9:16" },
  { key: "facebook_feed", label: "Facebook Feed", video: "4:5" }
];

export function platformMetadataForProject(project = {}) {
  const profile = project?.output_profile || {};
  if (project?.content_mode === "reel_creator") return [];
  if (project?.content_mode === "story_long_form" || profile.kind === "youtube_long_video") {
    return PLATFORM_METADATA.filter((item) => item.key === "youtube_long");
  }
  return PLATFORM_METADATA;
}

export function extractSourceAttributions(project = {}) {
  const candidates = [project?.source_attribution?.sources, project?.source_manifest?.sources, project?.sources, project?.production?.source_manifest?.sources, project?.production?.source_attribution?.sources];
  for (const key of ["sources/manifest.json", "source_manifest.json"]) {
    const raw = project?.files?.[key];
    if (raw) { try { candidates.push(JSON.parse(String(raw)).sources); } catch {} }
  }
  const seen = new Set(); const sources = [];
  for (const list of candidates) {
    if (!Array.isArray(list)) continue;
    for (const item of list) {
      if (!item || typeof item !== "object") continue;
      const url = String(item.post_url || item.source_url || item.url || "").trim();
      const credit = String(item.credit || item.attribution || item.publisher || item.account || "").trim();
      if (!url || !/^https:\/\//i.test(url) || !credit) continue;
      const key = url + "|" + credit; if (seen.has(key)) continue; seen.add(key);
      sources.push({ credit, url, title: String(item.title || item.description || "").trim() });
      if (sources.length >= 25) return sources;
    }
  }
  return sources;
}

export function buildSourceAttributionBlock(project = {}) {
  const sources = extractSourceAttributions(project);
  if (!sources.length) return "";
  return ["", "Sources & image credits:", ...sources.map((item, index) => (index + 1) + ". " + item.credit + (item.title ? " — " + item.title : "") + "\n" + item.url)].join("\n");
}

export function appendSourceAttribution(description, project = {}, max = 5000) {
  const base = String(description || "").trim();
  const block = buildSourceAttributionBlock(project);
  if (!block || base.includes("Sources & image credits:")) return base.slice(0, max);
  const suffix = block.slice(0, max);
  const prefix = base.slice(0, Math.max(0, max - suffix.length)).trimEnd();
  return prefix + suffix;
}
export function buildMetadataPrompt(project) {
  const script = String(project?.files?.["scripts/narration.txt"] || "");
  const topic = String(project?.topic || "Untitled story");
  const language = String(project?.script?.language || "English");
  const sourceBlock = buildSourceAttributionBlock(project);
  const platforms = platformMetadataForProject(project);
  const platformKeys = platforms.map((item) => item.key).join(", ");
  const platformFormats = platforms.map((item) => item.key + " = " + item.label + " (" + item.video + ")").join("\n");
  return `Create a platform-specific publishing metadata pack for UNTRACED.
Return ONLY valid JSON with exactly these ${platforms.length} top-level keys:
${platformKeys}.
Platform formats:
${platformFormats}
Each value must be an object with these fields:
title (string), description (string), caption (string), hashtags (array of strings),
tags (array of strings), category (string), made_for_kids (boolean),
visibility ("public"|"unlisted"|"private"), thumbnail_concept (string),
playlist (string).
Content language: ${language}. Topic: ${topic}.
Story script:
${script.slice(0, 12000)}
Verified source and credit records (include exact credits and URLs in every platform description and caption; never invent sources):
${sourceBlock || "No source records supplied. Do not invent credits or URLs."}

Rules:
- Keep every platform's copy distinct and tailored to its audience and format.
- YouTube titles <= 100 characters. Instagram caption <= 2200 characters.
- When source records are supplied, include the exact "Sources & image credits" section in every platform description and caption; preserve all URLs.
- Facebook descriptions <= 5000 characters. Avoid misleading claims and invented facts.
- Use a sensible YouTube category name; use empty string when not applicable.
- made_for_kids must be false unless the script clearly targets children; never guess it is for children.
- Default visibility to "private" so nothing can publish before explicit user approval.
- Use concise, relevant hashtags and search tags; do not keyword-stuff.
- Instagram and Facebook copy must include natural calls to action, not external link promises.
- THUMBNAIL CONCEPT (MANDATORY): Create a highly clickable, topic-specific visual concept that communicates one clear idea instantly at phone size. Use one dominant subject/face/object, a strong readable silhouette, expressive emotion or a visually striking action, dramatic but topic-appropriate lighting, rich foreground/background separation, and a simple uncluttered composition. Use a clear visual contrast or mystery clue when it genuinely fits the topic. The image must accurately represent the video and its payoff; no fake scenes, fabricated evidence, misleading shock imagery, random monsters, generic stock-photo concepts or unrelated symbols.
- Thumbnail composition: 16:9 landscape for YouTube long videos; 9:16 vertical cover-safe composition for Shorts/Reels when the platform format is vertical. Keep the main subject large and away from edge crops; leave clean negative space for optional separately-rendered title text. Describe focal subject, expression/action, setting, lighting, colour contrast and camera framing in thumbnail_concept.
- No baked-in text, logos, watermarks, borders or tiny details in the generated image. Thumbnail wording (if needed) must be a separate short 2–5 word phrase, high contrast and readable on a phone; never put the wording inside thumbnail_concept. Avoid clutter and excessive text.
- playlist may be empty if no appropriate playlist is known.
- Brand text is UNTRACED only. Never include a personal name.
- Return JSON only, no markdown fences or extra keys.`;
}

export function parseMetadataPack(raw, project = {}) {
  let value;
  try { value = JSON.parse(String(raw || "").trim()); }
  catch { throw new Error("AI returned invalid JSON for publishing metadata."); }
  const result = {};
  for (const item of platformMetadataForProject(project)) {
    const entry = value?.[item.key];
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
      throw new Error("Publishing metadata is missing " + item.label + ".");
    }
    const text = (key, max) => {
      const value = String(entry[key] ?? "").trim();
      if (value.length > max) throw new Error(item.label + " " + key + " exceeds " + max + " characters.");
      return value;
    };
    const hashtags = Array.isArray(entry.hashtags) ? entry.hashtags.map(v => String(v).trim()).filter(Boolean).slice(0, 20) : [];
    const tags = Array.isArray(entry.tags) ? entry.tags.map(v => String(v).trim()).filter(Boolean).slice(0, 30) : [];
    const visibility = ["public", "unlisted", "private"].includes(entry.visibility) ? entry.visibility : "private";
    result[item.key] = {
      title: text("title", 100),
      description: appendSourceAttribution(text("description", 5000), project, 5000),
      caption: appendSourceAttribution(text("caption", item.key === "instagram_reels" ? 2200 : 5000), project, item.key === "instagram_reels" ? 2200 : 5000),
      hashtags, tags,
      category: text("category", 80),
      made_for_kids: entry.made_for_kids === true,
      visibility,
      thumbnail_concept: text("thumbnail_concept", 500),
      playlist: text("playlist", 120),
      status: "pending"
    };
  }
  return result;
}

export function metadataReviewText(item, metadata) {
  const tags = (metadata.tags || []).join(", ") || "None";
  const hashtags = (metadata.hashtags || []).join(" ") || "None";
  return [
    "UNTRACED METADATA REVIEW",
    "Platform: " + item.label,
    "Video format: " + item.video,
    "Title: " + (metadata.title || "—"),
    "Description: " + (metadata.description || "—"),
    "Caption: " + (metadata.caption || "—"),
    "Hashtags: " + hashtags,
    "Tags: " + tags,
    "Category: " + (metadata.category || "Not applicable"),
    "Made for Kids: " + (metadata.made_for_kids ? "Yes" : "No"),
    "Visibility: " + metadata.visibility,
    "Thumbnail: " + (metadata.thumbnail_concept || "Not set"),
    "Playlist: " + (metadata.playlist || "Not set"),
    "Review this platform's metadata below. Nothing is published by approving metadata."
  ].join("\n");
}

export function metadataReviewKeyboard(ref, key) {
  return { inline_keyboard: [[
    { text: "Approve " + key.replace(/_/g, " "), callback_data: "meta_approve:" + ref + ":" + key },
    { text: "Edit copy", callback_data: "meta_edit:" + ref + ":" + key }
  ]] };
}

// Temporary publishing scope: only YouTube is auto-published. Meta metadata and
// OAuth integrations remain available for later re-enablement.
export function allMetadataApproved(metadata, project = {}) {
  const youtubeTargets = platformMetadataForProject(project)
    .filter(item => ["youtube_shorts", "youtube_long"].includes(item.key));
  // Preserve the existing no-metadata workflow behavior (e.g. Reel Creator).
  // Long-form story projects still require only their selected YouTube Long pack.
  return youtubeTargets.every(item => metadata?.[item.key]?.status === "approved");
}


export function hasExplicitPublishApproval(project, userId = "") {
  const approvedBy = String(project?.publish?.user_approved_by || "");
  return project?.status === "metadata_approved" &&
    project?.metadata?.status === "approved" &&
    allMetadataApproved(project?.metadata?.platforms, project) &&
    Boolean(String(project?.publish?.user_approved_at || "").trim()) &&
    (!String(userId || "").trim() || approvedBy === String(userId));
}
