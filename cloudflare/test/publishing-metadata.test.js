import test from "node:test";
import assert from "node:assert/strict";
import {
  PLATFORM_METADATA, buildMetadataPrompt, parseMetadataPack, extractSourceAttributions, buildSourceAttributionBlock,
  metadataReviewText, metadataReviewKeyboard, allMetadataApproved, hasExplicitPublishApproval, platformMetadataForProject
} from "../src/publishing_metadata.js";

function sample() {
  return Object.fromEntries(PLATFORM_METADATA.map(item => [item.key, {
    title: "A story title", description: "A clear description", caption: "A short caption",
    hashtags: ["#UNTRACED"], tags: ["story"], category: "Entertainment",
    made_for_kids: false, visibility: "private", thumbnail_concept: "Cinematic scene",
    playlist: ""
  }]));
}

test("metadata prompt requires bold, uncluttered, accurate, platform-shaped thumbnail concepts", () => {
  const prompt = buildMetadataPrompt({ topic: "The lost city", script: { language: "Marathi" }, files: { "scripts/narration.txt": "A city vanished." } });
  assert.match(prompt, /THUMBNAIL CONCEPT \(MANDATORY\)/i);
  assert.match(prompt, /highly clickable, topic-specific visual concept/i);
  assert.match(prompt, /phone size/i);
  assert.match(prompt, /16:9 landscape/i);
  assert.match(prompt, /9:16 vertical/i);
  assert.match(prompt, /2–5 word phrase/i);
  assert.match(prompt, /no fake scenes/i);
});

test("metadata prompt requests five platform-specific objects and private default", () => {
  const prompt = buildMetadataPrompt({ topic: "Haunted station", script: { language: "Marathi" }, files: { "scripts/narration.txt": "A train arrives." } });
  assert.match(prompt, /youtube_shorts/);
  assert.match(prompt, /facebook_feed/);
  assert.match(prompt, /private/);
  assert.match(prompt, /UNTRACED only/);
});

test("parses all five platform metadata entries with safe defaults", () => {
  const result = parseMetadataPack(JSON.stringify(sample()));
  assert.equal(Object.keys(result).length, 5);
  assert.equal(result.youtube_shorts.visibility, "private");
  assert.equal(result.instagram_reels.status, "pending");
  assert.equal(allMetadataApproved(result), false);
});

test("rejects incomplete metadata and overlong Instagram captions", () => {
  assert.throws(() => parseMetadataPack("{}"), /missing YouTube Shorts/);
  const value = sample();
  value.instagram_reels.caption = "x".repeat(2201);
  assert.throws(() => parseMetadataPack(JSON.stringify(value)), /exceeds 2200/);
});

test("metadata review uses plain text and bounded callback data", () => {
  const item = PLATFORM_METADATA[0];
  const text = metadataReviewText(item, parseMetadataPack(JSON.stringify(sample())).youtube_shorts);
  assert.match(text, /Platform: YouTube Shorts/);
  assert.doesNotMatch(text, /\|---\|/);
  const keyboard = metadataReviewKeyboard("0123456789abcdef", item.key);
  const data = keyboard.inline_keyboard[0][0].callback_data;
  assert.ok(data.length <= 64);
  assert.equal(data, "meta_approve:0123456789abcdef:youtube_shorts");
});

test("all metadata must be approved before stage completes", () => {
  const value = parseMetadataPack(JSON.stringify(sample()));
  for (const item of PLATFORM_METADATA) value[item.key].status = "approved";
  assert.equal(allMetadataApproved(value), true);
});


test("YouTube publishing is blocked until a separate final user approval is recorded", () => {
  const platforms = parseMetadataPack(JSON.stringify(sample()));
  for (const item of PLATFORM_METADATA) platforms[item.key].status = "approved";
  const project = {
    status: "metadata_approved",
    metadata: { status: "approved", platforms }
  };
  assert.equal(hasExplicitPublishApproval(project, "12345"), false);
  project.publish = { user_approved_at: "2026-12-13T17:00:00.000Z", user_approved_by: "12345" };
  assert.equal(hasExplicitPublishApproval(project, "12345"), true);
  assert.equal(hasExplicitPublishApproval(project, "99999"), false);
  project.status = "awaiting_metadata_approval";
  assert.equal(hasExplicitPublishApproval(project, "12345"), false);
});


test("source records are carried into all platform descriptions and captions automatically", () => {
  const project = { topic: "India match", source_attribution: { sources: [
    { credit: "@BCCI", post_url: "https://x.com/BCCI/status/123", title: "Official match photo" },
    { credit: "ICC Media", source_url: "https://example.org/photo.jpg" }
  ] } };
  assert.equal(extractSourceAttributions(project).length, 2);
  assert.match(buildSourceAttributionBlock(project), /Sources & image credits:/);
  assert.match(buildMetadataPrompt(project), /https:\/\/x.com\/BCCI\/status\/123/);
  const pack = parseMetadataPack(JSON.stringify(sample()), project);
  for (const item of PLATFORM_METADATA) {
    assert.match(pack[item.key].description, /@BCCI/);
    assert.match(pack[item.key].description, /https:\/\/x.com\/BCCI\/status\/123/);
    assert.match(pack[item.key].caption, /Sources & image credits:/);
  }
});

test("metadata source attribution ignores incomplete or non-HTTPS source entries", () => {
  const project = { sources: [
    { credit: "@account", url: "http://x.com/post" }, { url: "https://x.com/post" },
    { credit: "@valid", post_url: "https://x.com/valid/status/1" }
  ] };
  assert.deepEqual(extractSourceAttributions(project), [{ credit: "@valid", url: "https://x.com/valid/status/1", title: "" }]);
});

test("Story long-form profile requests and validates only YouTube Long metadata", () => {
  const project = {
    content_mode: "story_long_form",
    output_profile: { kind: "youtube_long_video", aspect_ratio: "16:9", target: "youtube" },
    topic: "A forgotten fort",
    script: { language: "Marathi" },
    files: { "scripts/narration.txt": "A forgotten fort appears at dawn." }
  };
  const selected = platformMetadataForProject(project);
  assert.deepEqual(selected.map((item) => item.key), ["youtube_long"]);
  const prompt = buildMetadataPrompt(project);
  assert.match(prompt, /youtube_long/);
  assert.doesNotMatch(prompt, /youtube_shorts|instagram_reels|facebook_reels|facebook_feed/);
  const pack = parseMetadataPack(JSON.stringify({
    youtube_long: {
      title: "A Forgotten Fort", description: "Story", caption: "Watch the story",
      hashtags: ["#history"], tags: ["history"], category: "Entertainment",
      made_for_kids: false, visibility: "private", thumbnail_concept: "Fort at dawn", playlist: ""
    }
  }), project);
  assert.deepEqual(Object.keys(pack), ["youtube_long"]);
  assert.equal(allMetadataApproved(pack, project), false);
  pack.youtube_long.status = "approved";
  assert.equal(allMetadataApproved(pack, project), true);
});

test("Reel Creator projects do not request YouTube Long or social publishing metadata", () => {
  const project = { content_mode: "reel_creator", output_profile: { required_aspects: ["9:16"] } };
  assert.deepEqual(platformMetadataForProject(project), []);
  assert.equal(allMetadataApproved({}, project), true);
});
