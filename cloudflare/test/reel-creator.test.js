import test from "node:test";
import assert from "node:assert/strict";
import { buildReelScriptPrompt, reelScriptMaxOutputTokens } from "../src/reel_creator.js";

test("Topic-to-Reel prompt requires a hook-first original script in the selected language", () => {
  const prompt = buildReelScriptPrompt({ mode:"topic", topic:"Why the sky changes colour", language:"Marathi", durationSeconds:30 });
  assert.match(prompt, /first sentence/);
  assert.match(prompt, /Marathi/);
  assert.match(prompt, /30 seconds/);
  assert.match(prompt, /TOPIC TO REEL/);
  assert.match(prompt, /Return only the spoken narration/);
  assert.match(prompt, /Never add a spoken UNTRACED sign-off/);
});

test("Script-to-Reel prompt preserves source meaning and avoids unsupported facts", () => {
  const prompt = buildReelScriptPrompt({ mode:"script", sourceScript:"The old bridge was built in 1920.", language:"Hindi", durationSeconds:15 });
  assert.match(prompt, /SCRIPT TO REEL/);
  assert.match(prompt, /preserving its central meaning and factual claims/);
  assert.match(prompt, /The old bridge was built in 1920/);
  assert.match(prompt, /do not add unsupported facts/i);
});

test("Reel prompt clamps unsupported durations to the supported 15–60 second range", () => {
  const prompt = buildReelScriptPrompt({ mode:"topic", topic:"Test", language:"English", durationSeconds:180 });
  assert.match(prompt, /60 seconds/);
});

test("Reel generation reserves enough completion tokens for GPT-OSS reasoning and spoken output", () => {
  assert.equal(reelScriptMaxOutputTokens(15), 1200);
  assert.equal(reelScriptMaxOutputTokens(30), 1200);
  assert.equal(reelScriptMaxOutputTokens(60), 1800);
  assert.equal(reelScriptMaxOutputTokens(180), 1800);
});
