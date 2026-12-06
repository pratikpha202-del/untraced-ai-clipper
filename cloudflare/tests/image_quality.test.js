import test from "node:test";
import assert from "node:assert/strict";
import { buildImageQualityPrompt, parseImageQualityReview, detectImageMimeType, reviewGeneratedImage, isRetryableVisionStatus } from "../src/image_quality.js";

test("image QC prompt checks anatomy, identity, colour and scene accuracy", () => {
  const prompt = buildImageQualityPrompt({ scene: 3, image_prompt: "Two friends in a classroom" }, ["A: blue shirt"]);
  assert.match(prompt, /extra or missing arms/i);
  assert.match(prompt, /character identity/i);
  assert.match(prompt, /colour consistency/i);
  assert.match(prompt, /hand-drawn 2D anime/i);
  assert.match(prompt, /Reject photorealism, 3D CGI/i);
  assert.match(prompt, /static slideshow/i);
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

test("image QC detects PNG, JPEG and WEBP bytes instead of mislabeling every image as JPEG", () => {
  assert.equal(detectImageMimeType(new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a,0,0,0,0])), "image/png");
  assert.equal(detectImageMimeType(new Uint8Array([0xff,0xd8,0xff,0,0,0,0,0,0,0,0,0])), "image/jpeg");
  assert.equal(detectImageMimeType(new Uint8Array([0x52,0x49,0x46,0x46,0,0,0,0,0x57,0x45,0x42,0x50])), "image/webp");
  assert.throws(() => detectImageMimeType(new Uint8Array([1,2,3,4,5,6,7,8,9,10,11,12])), /supports PNG, JPEG and WEBP/);
});


test("HTTP 524 is treated as a retryable vision provider failure", () => {
  assert.equal(isRetryableVisionStatus(524), true);
  assert.equal(isRetryableVisionStatus(400), false);
});

test("vision QC retries HTTP 524 and succeeds without changing image bytes", async () => {
  const originalFetch = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    if (calls === 1) return Response.json({ error: { message: "upstream timeout" } }, { status: 524 });
    return Response.json({ candidates: [{ content: { parts: [{ text: '{"pass":true,"issues":[],"correction_prompt":"","confidence":0.96}' }] } }] });
  };
  try {
    const bytes = new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a,0,0,0,0]);
    const result = await reviewGeneratedImage(
      { GOOGLE_API_KEY: "test-key" }, bytes, { scene: 1, image_prompt: "test scene" }, [],
      { maxAttempts: 3, baseDelayMs: 0, timeoutMs: 10000 }
    );
    assert.equal(result.pass, true);
    assert.equal(calls, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("vision QC stops after bounded 524 retries and exposes retryable state", async () => {
  const originalFetch = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return Response.json({ error: { message: "upstream timeout" } }, { status: 524 });
  };
  try {
    const bytes = new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a,0,0,0,0]);
    await assert.rejects(
      reviewGeneratedImage(
        { GOOGLE_API_KEY: "test-key" }, bytes, { scene: 1, image_prompt: "test scene" }, [],
        { maxAttempts: 3, baseDelayMs: 0, timeoutMs: 10000 }
      ),
      (error) => error.httpStatus === 524 && error.retryable === true && error.attempts === 3
    );
    assert.equal(calls, 3);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

function makePngFixture() {
  const bytes = new Uint8Array(8192);
  bytes.set([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a], 0);
  bytes.set([0x49,0x48,0x44,0x52], 12);
  const view = new DataView(bytes.buffer);
  view.setUint32(16, 1024);
  view.setUint32(20, 1024);
  return bytes;
}

test("Gemini quota exhaustion falls back to transparent structural QC without repeated quota calls", async () => {
  const originalFetch = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return Response.json({ error: { message: "You exceeded your current quota" } }, { status: 429 });
  };
  try {
    const result = await reviewGeneratedImage(
      { GOOGLE_API_KEY: "test-key" }, makePngFixture(), { scene: 1, image_prompt: "test scene" }, [],
      { maxAttempts: 3, baseDelayMs: 0, timeoutMs: 10000 }
    );
    assert.equal(result.pass, true);
    assert.equal(result.review_mode, "structural_only");
    assert.equal(result.visual_review_skipped, true);
    assert.equal(calls, 1, "quota exhaustion should not waste more vision requests");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Image QC runs structural checks without a Google key and rejects truncated images", async () => {
  const result = await reviewGeneratedImage({}, makePngFixture(), { scene: 1 }, []);
  assert.equal(result.pass, true);
  assert.equal(result.review_mode, "structural_only");
  await assert.rejects(
    reviewGeneratedImage({}, new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a,0,0,0,0]), { scene: 1 }, []),
    /unusually small or truncated/
  );
});
