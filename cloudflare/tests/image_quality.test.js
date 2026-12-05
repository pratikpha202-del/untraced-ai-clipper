import test from "node:test";
import assert from "node:assert/strict";
import { buildImageQualityPrompt, parseImageQualityReview } from "../src/image_quality.js";

test("image QC prompt checks anatomy, identity, colour and scene accuracy", () => {
  const prompt = buildImageQualityPrompt({ scene: 3, image_prompt: "Two friends in a classroom" }, ["A: blue shirt"]);
  assert.match(prompt, /extra or missing arms/i);
  assert.match(prompt, /character identity/i);
  assert.match(prompt, /colour consistency/i);
  assert.match(prompt, /Two friends in a classroom/);
});

test("image QC parser accepts a clean pass", () => {
  assert.deepEqual(parseImageQualityReview('{"pass":true,"issues":[],"correction_prompt":"","confidence":0.95}'), {
    pass: true, issues: [], correction_prompt: "", confidence: 0.95
  });
});

test("image QC parser fails closed when defects are reported", () => {
  const result = parseImageQualityReview('{"pass":true,"issues":["extra arm"],"correction_prompt":"Remove extra arm","confidence":0.8}');
  assert.equal(result.pass, false);
  assert.deepEqual(result.issues, ["extra arm"]);
  assert.equal(result.correction_prompt, "Remove extra arm");
});

test("image QC parser rejects malformed or ambiguous results", () => {
  assert.throws(() => parseImageQualityReview("not json"), /invalid JSON/i);
  assert.throws(() => parseImageQualityReview('{"issues":[]}'), /boolean pass/i);
});

test("image QC rejects low-confidence approvals", () => {
  const result = parseImageQualityReview('{"pass":true,"issues":[],"correction_prompt":"","confidence":0.42}');
  assert.equal(result.pass, false);
});
