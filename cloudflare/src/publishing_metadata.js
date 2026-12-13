export const PLATFORM_METADATA = [
  { key: "youtube_shorts", label: "YouTube Shorts", video: "9:16" },
  { key: "youtube_long", label: "YouTube Long Video", video: "16:9" },
  { key: "instagram_reels", label: "Instagram Reels", video: "9:16" },
  { key: "facebook_reels", label: "Facebook Reels", video: "9:16" },
  { key: "facebook_feed", label: "Facebook Feed", video: "4:5" }
];

export function buildMetadataPrompt(project) {
  const script = String(project?.files?.["scripts/narration.txt"] || "");
  const topic = String(project?.topic || "Untitled story");
  const language = String(project?.script?.language || "English");
  return `Create a platform-specific publishing metadata pack for UNTRACED.
Return ONLY valid JSON with exactly these five top-level keys:
youtube_shorts, youtube_long, instagram_reels, facebook_reels, facebook_feed.
Each value must be an object with these fields:
title (string), description (string), caption (string), hashtags (array of strings),
tags (array of strings), category (string), made_for_kids (boolean),
visibility ("public"|"unlisted"|"private"), thumbnail_concept (string),
playlist (string).
Content language: ${language}. Topic: ${topic}.
Story script:
${script.slice(0, 12000)}

Rules:
- Keep every platform's copy distinct and tailored to its audience and format.
- YouTube titles <= 100 characters. Instagram caption <= 2200 characters.
- Facebook descriptions <= 5000 characters. Avoid misleading claims and invented facts.
- Use a sensible YouTube category name; use empty string when not applicable.
- made_for_kids must be false unless the script clearly targets children; never guess it is for children.
- Default visibility to "private" so nothing can publish before explicit user approval.
- Use concise, relevant hashtags and search tags; do not keyword-stuff.
- Instagram and Facebook copy must include natural calls to action, not external link promises.
- Thumbnail concept must describe an image only; no text baked into the image.
- playlist may be empty if no appropriate playlist is known.
- Brand text is UNTRACED only. Never include a personal name.
- Return JSON only, no markdown fences or extra keys.`;
}

export function parseMetadataPack(raw) {
  let value;
  try { value = JSON.parse(String(raw || "").trim()); }
  catch { throw new Error("AI returned invalid JSON for publishing metadata."); }
  const result = {};
  for (const item of PLATFORM_METADATA) {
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
      description: text("description", 5000),
      caption: text("caption", item.key === "instagram_reels" ? 2200 : 5000),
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

export function allMetadataApproved(metadata) {
  return PLATFORM_METADATA.every(item => metadata?.[item.key]?.status === "approved");
}


export function hasExplicitPublishApproval(project, userId = "") {
  const approvedBy = String(project?.publish?.user_approved_by || "");
  return project?.status === "metadata_approved" &&
    project?.metadata?.status === "approved" &&
    allMetadataApproved(project?.metadata?.platforms) &&
    Boolean(String(project?.publish?.user_approved_at || "").trim()) &&
    (!String(userId || "").trim() || approvedBy === String(userId));
}
