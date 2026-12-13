import test from "node:test";
import assert from "node:assert/strict";
import { buildCommentaryPrompt, parseCommentaryCommand, validateCommentaryScript } from "../src/commentary.js";

test("parses /news as Marathi-first short commentary", () => {
  const request = parseCommentaryCommand("/news India vs Australia | 340/10, Kohli 136 | Marathi");
  assert.equal(request.mode, "news");
  assert.equal(request.topic, "India vs Australia");
  assert.equal(request.language, "Marathi");
  assert.equal(request.sourceNotes, "340/10, Kohli 136");
  assert.equal(request.durationSeconds, 40);
});

test("parses /deep with the default Marathi language", () => {
  const request = parseCommentaryCommand("/deep Why India's middle order collapsed");
  assert.equal(request.mode, "deep");
  assert.equal(request.language, "Marathi");
  assert.equal(request.durationSeconds, 180);
});

test("rejects missing topics with a useful usage message", () => {
  assert.match(parseCommentaryCommand("/news").error, /Usage:/);
});

test("prompt requires a fast, fact-safe hook and prohibits invented cricket facts", () => {
  const prompt = buildCommentaryPrompt({
    mode: "news", topic: "India match", language: "Marathi", sourceNotes: ""
  });
  assert.match(prompt, /first 2\.5 seconds/i);
  assert.match(prompt, /Do not invent scores/i);
  assert.match(prompt, /35–45 seconds/);
});

test("validates the requested commentary word-count band", () => {
  assert.equal(validateCommentaryScript(Array(80).fill("word").join(" "), "news").words, 80);
  assert.throws(() => validateCommentaryScript("too short", "news"), /outside the news target/);
});

test("D1 migration creates isolated commentary projects and status index", async () => {
  const { readFile } = await import("node:fs/promises");
  const sql = await readFile(new URL("../migrations/0019_commentary_projects.sql", import.meta.url), "utf8");
  assert.match(sql, /CREATE TABLE IF NOT EXISTS commentary_projects/);
  assert.match(sql, /source_notes TEXT NOT NULL DEFAULT/);
  assert.match(sql, /mode IN \('news', 'deep'\)/);
  assert.match(sql, /idx_commentary_projects_user_status/);
});
