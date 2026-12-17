import test from "node:test";
import assert from "node:assert/strict";
import { buildScriptPrompt, createProjectManifest, parseStoryRequest, slugify, splitMessage } from "../src/logic.js";

test("parses Marathi story command and legacy duration", () => {
  const parsed = parseStoryRequest("/story Haunted fort | Marathi | 10");
  assert.equal(parsed.topic, "Haunted fort");
  assert.equal(parsed.language, "Marathi");
  assert.equal(parsed.minutes, 10);
  assert.equal(parsed.durationLabel, "10");
});
test("uses new default range and safely supports legacy numeric durations", () => {
  const defaults = parseStoryRequest("/script Mystery");
  assert.equal(defaults.language, "English");
  assert.equal(defaults.durationLabel, "5-7");
  assert.equal(defaults.minutes, 6);
  assert.equal(parseStoryRequest("/story Mystery | Hindi | 2").minutes, 2);
  assert.equal(parseStoryRequest("/story Mystery | Hindi | 99").minutes, 15);
});
test("rejects missing topic", () => assert.throws(() => parseStoryRequest("/story"), /Topic missing/));
test("creates 70-scene project manifest", () => {
  const manifest = createProjectManifest("Ocean mysteries", new Date("2026-12-01T12:00:00.000Z"));
  assert.equal(manifest.scenes.length, 70);
  assert.equal(manifest.scenes[0].filename, "scene_001.png");
  assert.equal(manifest.topic, "Ocean mysteries");
});
test("splits long Telegram messages without losing content", () => {
  const input = "word ".repeat(1200);
  const chunks = splitMessage(input, 500);
  assert.ok(chunks.length > 1);
  assert.ok(chunks.every((chunk) => chunk.length <= 500));
  assert.equal(chunks.join(" ").replace(/\s+/g, " ").trim(), input.replace(/\s+/g, " ").trim());
});
test("builds the existing target-duration prompt", () => {
  assert.match(buildScriptPrompt("Lost city", "English", 8), /approximately 1080 spoken words/);
});

test("script prompt designs retention beyond the opening hook with beat progression and honest payoffs", () => {
  const prompt = buildScriptPrompt("The lost city", "English", 8);
  assert.match(prompt, /silently create 3 genuinely different hook candidates/i);
  assert.match(prompt, /RETENTION THROUGH THE WHOLE STORY/i);
  assert.match(prompt, /CURIOSITY LOOPS/i);
  assert.match(prompt, /roughly every 20–40 seconds/i);
  assert.match(prompt, /ANTI-DROP-OFF PACING/i);
  assert.match(prompt, /GENRE-SPECIFIC INTEREST/i);
  assert.match(prompt, /SCENE VALUE/i);
  assert.match(prompt, /PAYOFF AND HONESTY/i);
  assert.match(prompt, /do not manufacture a twist/i);
});

test("script prompt requires a topic-specific hook and continuous narration without spoken chapters", () => {
  const prompt = buildScriptPrompt("Abandoned places", "Hindi", 8);
  assert.match(prompt, /powerful, topic-specific 3–5 second hook/i);
  assert.match(prompt, /continuous narration/i);
  assert.match(prompt, /NEVER speak chapter\/part\/section numbers or labels/i);
  assert.match(prompt, /Do not print section headings/i);
});

test("script prompt requires a natural spoken CTA without channel-name sign-off", () => {
  const prompt = buildScriptPrompt("Abandoned places", "Marathi", 8);
  assert.match(prompt, /short, natural SPOKEN CTA/i);
  assert.match(prompt, /Do not add a channel-name sign-off or promotional branding/i);
  assert.doesNotMatch(prompt, /Say UNTRACED exactly once/i);
  assert.match(prompt, /YouTube long = Like, Subscribe, and turn on notifications/i);
});

test("script prompt keeps character dialogue separate from narrator prose", () => {
  const prompt = buildScriptPrompt("A mystery story", "English", 8);
  assert.match(prompt, /separate speaker-assigned scene dialogue/i);
  assert.match(prompt, /emotional intent/i);
});
test("slugifies project topics", () => assert.equal(slugify("My First Video!"), "my-first-video"));

test("story duration ranges and script length are parsed correctly", () => {
  assert.deepEqual(parseStoryRequest("/story Haunted room | Marathi | 2-3").durationRange, [2,3]);
  assert.deepEqual(parseStoryRequest("/story Haunted room | Hindi | 5-7").durationRange, [5,7]);
  assert.deepEqual(parseStoryRequest("/story Haunted room | English | 7-15").durationRange, [7,15]);
  assert.equal(parseStoryRequest("/story Haunted room | English | 8").minutes, 8);
  assert.match(buildScriptPrompt("Haunted room","Marathi",6,"5-7"),/Target duration: 5-7 minutes/);
});

test("interprets a plain-language Hindi request as a multi-part series", () => {
  const parsed = parseStoryRequest("Make an interesting historical mystery series about the lost Roanoke colony in Hindi, 5 parts, with a strong opening hook.");
  assert.equal(parsed.topic, "Make an interesting historical mystery series about the lost Roanoke colony in Hindi, 5 parts, with a strong opening hook");
  assert.equal(parsed.language, "Hindi");
  assert.equal(parsed.seriesRequested, true);
  assert.equal(parsed.partCount, 5);
  assert.equal(parsed.autoInterpreted, true);
});
test("preserves a full free-form creative brief while extracting a short working topic", () => {
  const brief = "Atlantis: explain the legend, archaeological evidence, scientific theories, and what remains unproven. Make it engaging, not horror.";
  const parsed = parseStoryRequest(brief);
  assert.equal(parsed.brief, brief);
  assert.equal(parsed.topic, "Atlantis: explain the legend, archaeological evidence, scientific theories, and what remains unproven");
  assert.equal(parsed.language, "Hindi");
  assert.equal(parsed.seriesRequested, false);
});
test("keeps explicit legacy command language and duration parsing", () => {
  const parsed = parseStoryRequest("/story Lost city | Marathi | 7-15");
  assert.equal(parsed.language, "Marathi");
  assert.equal(parsed.durationLabel, "7-15");
  assert.equal(parsed.autoInterpreted, false);
});
test("script prompt uses the full brief and creates only the first connected series part", () => {
  const prompt = buildScriptPrompt("Roanoke mystery", "Hindi", 6, "5-7", {
    brief: "A historically grounded 5-part mystery series about Roanoke",
    seriesRequested: true,
    partCount: 5
  });
  assert.match(prompt, /USER MESSAGE \/ CREATIVE BRIEF/i);
  assert.match(prompt, /connected 5-part series/i);
  assert.match(prompt, /Write ONLY Part 1 now/i);
  assert.match(prompt, /cliffhanger/i);
});

test("understands mixed Romanized Marathi/Hinglish instructions and explicit output language", () => {
  const parsed = parseStoryRequest("Ek mystery story banav, Hindi madhe, 5 parts pahijet, 7 min duration, opening hook strong thev.");
  assert.equal(parsed.language, "Hindi");
  assert.equal(parsed.seriesRequested, true);
  assert.equal(parsed.partCount, 5);
  assert.equal(parsed.durationLabel, "7");
  assert.match(parsed.brief, /opening hook strong thev/i);
});
test("understands explicit Marathi output language written in Roman script", () => {
  const parsed = parseStoryRequest("Make a mystery story, Marathi madhe banav, 5 parts.");
  assert.equal(parsed.language, "Marathi");
  assert.equal(parsed.seriesRequested, true);
  assert.equal(parsed.partCount, 5);
});
test("understands Hindi output language written in Roman script and duration in minutes", () => {
  const parsed = parseStoryRequest("Lost city mystery Hindi mein banao, 8 min.");
  assert.equal(parsed.language, "Hindi");
  assert.equal(parsed.durationLabel, "8");
});

test("later connected series parts continue from saved continuity without restarting", () => {
  const prompt = buildScriptPrompt("Roanoke mystery", "Hindi", 6, "5-7", {
    brief: "Continue the established mystery",
    seriesPartNumber: 2,
    partCount: 5,
    seriesContinuityContext: "The colony disappeared; the last scene revealed a strange carved symbol."
  });
  assert.match(prompt, /Write ONLY Part 2/i);
  assert.match(prompt, /Continue directly from the previous approved part/i);
  assert.match(prompt, /strange carved symbol/i);
  assert.match(prompt, /except when this is the final part/i);
  assert.doesNotMatch(prompt, /Write ONLY Part 1 now/i);
});


test("supports multiple story genres and requires hook-first opening without channel sign-off", () => {
  const prompt = buildScriptPrompt("A young inventor changes her village", "Marathi", 6);
  assert.match(prompt, /romance, comedy, action\/adventure, mystery, thriller, horror/i);
  assert.match(prompt, /NEVER default to horror/i);
  assert.match(prompt, /first spoken line must be a powerful, topic-specific 3–5 second hook/i);
  assert.match(prompt, /core promise of the video title/i);
  assert.match(prompt, /first audio line and drive the opening visual/i);
  assert.match(prompt, /LANGUAGE AND GRAMMAR QA/i);
  assert.match(prompt, /natural contemporary Marathi/i);
  assert.match(prompt, /VOICE PERFORMANCE MAP/i);
  assert.match(prompt, /NO SPOKEN BRANDING/i);
  assert.match(prompt, /never say or print UNTRACED/i);
  assert.match(prompt, /Do not add a channel-name sign-off or promotional branding/i);
  assert.doesNotMatch(prompt, /Say UNTRACED exactly once/i);
});

test("historical and scientific topics use factual documentary standards, not invented plot facts", () => {
  const history = buildScriptPrompt("An ancient underwater city discovered beneath the sea", "Marathi", 8);
  const science = buildScriptPrompt("How black holes form", "Hindi", 6);
  for (const prompt of [history, science]) {
    assert.match(prompt, /FACTUAL DOCUMENTARY \/ HISTORY \/ SCIENCE MODE/);
    assert.match(prompt, /Never invent people, events, discoveries/);
    assert.match(prompt, /do not accept that premise as true/i);
    assert.match(prompt, /never fill evidence gaps with imagination/i);
  }
});

test("explicit fictional story mode allows invention without presenting it as real", () => {
  const prompt = buildScriptPrompt("A fictional story about a lost underwater kingdom", "Marathi", 6);
  assert.match(prompt, /FICTION \/ STORY MODE/);
  assert.match(prompt, /You may invent characters, events, dialogue/);
  assert.match(prompt, /Do not present invented events.*as real-world facts/);
  assert.doesNotMatch(prompt, /FACTUAL DOCUMENTARY \/ HISTORY \/ SCIENCE MODE/);
});

test("explicit contentMode overrides topic inference when the user clearly requests fiction or documentary", () => {
  const fictionalHistory = buildScriptPrompt("A fictional story set in ancient Rome", "English", 6, "6", { contentMode: "fiction" });
  const factualStoryLabel = buildScriptPrompt("Tell the true history of a real kingdom", "English", 6, "6", { contentMode: "documentary" });
  assert.match(fictionalHistory, /FICTION \/ STORY MODE/);
  assert.match(factualStoryLabel, /FACTUAL DOCUMENTARY \/ HISTORY \/ SCIENCE MODE/);
});

test("Devanagari history and science topics are detected as factual documentary content", () => {
  const prompt = buildScriptPrompt("समुद्राखाली सापडलेलं प्राचीन शहर", "Marathi", 8);
  assert.match(prompt, /FACTUAL DOCUMENTARY \/ HISTORY \/ SCIENCE MODE/);
  assert.match(prompt, /do not accept that premise as true/i);
});

test("Devanagari fictional story wording selects fiction mode", () => {
  const prompt = buildScriptPrompt("एका काल्पनिक राज्याची कथा", "Marathi", 6);
  assert.match(prompt, /FICTION \/ STORY MODE/);
  assert.doesNotMatch(prompt, /FACTUAL DOCUMENTARY \/ HISTORY \/ SCIENCE MODE/);
});
