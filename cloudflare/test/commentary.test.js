import test from "node:test";
import assert from "node:assert/strict";
import { buildCommentaryPrompt, parseCommentaryCommand, validateCommentaryScript } from "../src/commentary.js";

test("parses /news without choosing a language or duration automatically", () => {
  const request = parseCommentaryCommand("/news India vs Australia | 340/10, Kohli 136 | Marathi");
  assert.equal(request.mode, "news");
  assert.equal(request.topic, "India vs Australia");
  assert.equal(request.language, null);
  assert.equal(request.sourceNotes, "340/10, Kohli 136");
  assert.equal(request.durationSeconds, null);
});

test("parses /deep without choosing a language or duration automatically", () => {
  const request = parseCommentaryCommand("/deep Why India's middle order collapsed");
  assert.equal(request.mode, "deep");
  assert.equal(request.language, null);
  assert.equal(request.durationSeconds, null);
});

test("rejects missing topics with a useful usage message", () => {
  assert.match(parseCommentaryCommand("/news").error, /Usage:/);
});

test("prompt requires a fast, fact-safe hook and prohibits invented cricket facts", () => {
  const prompt = buildCommentaryPrompt({
    mode: "news", topic: "India match", language: "Marathi", durationSeconds: 40, sourceNotes: ""
  });
  assert.match(prompt, /first 3–5 seconds/i);
  assert.match(prompt, /Do not invent scores/i);
  assert.match(prompt, /40 seconds/);
  assert.match(prompt, /MANDATORY SPOKEN END CTA/i);
  assert.match(prompt, /same narrator TTS voice/i);
});

test("validates the requested commentary word-count band", () => {
  assert.equal(validateCommentaryScript(Array(80).fill("word").join(" "), "news", 40).words, 80);
  assert.throws(() => validateCommentaryScript("too short", "news", 40), /outside the news target/);
});

test("D1 migration creates isolated commentary projects and status index", async () => {
  const { readFile } = await import("node:fs/promises");
  const sql = await readFile(new URL("../migrations/0019_commentary_projects.sql", import.meta.url), "utf8");
  assert.match(sql, /CREATE TABLE IF NOT EXISTS commentary_projects/);
  assert.match(sql, /source_notes TEXT NOT NULL DEFAULT/);
  assert.match(sql, /mode IN \('news', 'deep'\)/);
  assert.match(sql, /idx_commentary_projects_user_status/);
});


test("commentary prompt requires multiple hooks, retention beats and truthful payoff", () => {
  const prompt = buildCommentaryPrompt({ mode: "news", language: "Marathi", topic: "A major development", durationSeconds: 40 });
  assert.match(prompt, /silently draft 3 distinct topic-specific hook options/i);
  assert.match(prompt, /RETENTION BEATS/i);
  assert.match(prompt, /NO DROP-OFF FILLER/i);
  assert.match(prompt, /TRUTHFUL PAYOFF/i);
  assert.match(prompt, /Never say UNTRACED/i);
});
