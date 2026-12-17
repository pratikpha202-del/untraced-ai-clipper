import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const source = await readFile(path.join(here, "../src/reel_swapper.js"), "utf8");

test("source Reel intake fails closed instead of dispatching to legacy dubbing/reframe", () => {
  const start = source.indexOf("    if(media||sourceUrl){");
  const end = source.indexOf("    if(!media&&!sourceUrl){", start);
  assert.notEqual(start, -1, "source upload handler exists");
  assert.ok(end > start, "source upload handler has a bounded block");
  const handler = source.slice(start, end);
  assert.match(handler, /identity-bound multi-person tracking/);
  assert.match(handler, /render सुरू केलेला नाही/);
  assert.match(handler, /Original video\/audio बदललेले नाहीत/);
  assert.doesNotMatch(handler, /dispatchTrackedReel\s*\(/);
  assert.doesNotMatch(handler, /step\s*=\s*["']language["']/);
});

test("source Reel setup does not ask for language or duration", () => {
  assert.match(source, /SOURCE VIDEO — SPEAKER REPLACEMENT/);
  assert.match(source, /Original duration, framing and audio will be preserved/);
  assert.doesNotMatch(source, /I will ask language and duration before rendering/);
});
