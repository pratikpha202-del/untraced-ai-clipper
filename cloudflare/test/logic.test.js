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
test("slugifies project topics", () => assert.equal(slugify("My First Video!"), "my-first-video"));

test("story duration ranges and script length are parsed correctly", () => {
  assert.deepEqual(parseStoryRequest("/story Haunted room | Marathi | 2-3").durationRange, [2,3]);
  assert.deepEqual(parseStoryRequest("/story Haunted room | Hindi | 5-7").durationRange, [5,7]);
  assert.deepEqual(parseStoryRequest("/story Haunted room | English | 7-15").durationRange, [7,15]);
  assert.equal(parseStoryRequest("/story Haunted room | English | 8").minutes, 8);
  assert.match(buildScriptPrompt("Haunted room","Marathi",6,"5-7"),/Target duration: 5-7 minutes/);
});
