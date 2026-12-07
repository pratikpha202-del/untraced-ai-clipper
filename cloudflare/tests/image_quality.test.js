import test from "node:test";
import assert from "node:assert/strict";
import { buildImageQualityPrompt, parseImageQualityReview, detectImageMimeType, reviewGeneratedImage, isRetryableVisionStatus } from "../src/image_quality.js";

function makePngFixture() {
  const bytes = new Uint8Array(8192);
  bytes.set([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a], 0);
  bytes.set([0x49,0x48,0x44,0x52], 12);
  const view = new DataView(bytes.buffer);
  view.setUint32(16, 1024);
  view.setUint32(20, 1024);
  return bytes;
}

test("image QC prompt checks identity, anatomy, colour, scene accuracy and 2D anime art direction", () => {
  const prompt = buildImageQualityPrompt({ scene: 3, image_prompt: "Two friends in a classroom" }, ["A: blue shirt"]);
  assert.match(prompt, /extra or missing arms/i);
  assert.match(prompt, /character identity/i);
  assert.match(prompt, /colour consistency/i);
  assert.match(prompt, /hand-drawn 2D anime/i);
  assert.match(prompt, /Reject photorealism, 3D CGI/i);
  assert.match(prompt, /static slideshow/i);
  assert.match(prompt, /Two friends in a classroom/);
});

test("image QC parser accepts a confident clean pass", () => {
  assert.deepEqual(parseImageQualityReview('{"pass":true,"issues":[],"correction_prompt":"","confidence":0.95}'), {
    pass: true, issues: [], correction_prompt: "", confidence: 0.95
  });
});

test("image QC parser rejects defects, malformed output and low confidence", () => {
  const defect = parseImageQualityReview('{"pass":true,"issues":["extra arm"],"correction_prompt":"Remove extra arm","confidence":0.8}');
  assert.equal(defect.pass, false);
  assert.deepEqual(defect.issues, ["extra arm"]);
  assert.equal(defect.correction_prompt, "Remove extra arm");
  assert.throws(() => parseImageQualityReview("not json"), /invalid JSON/i);
  assert.throws(() => parseImageQualityReview('{"issues":[]}'), /boolean pass/i);
  assert.equal(parseImageQualityReview('{"pass":true,"issues":[],"confidence":0.42}').pass, false);
});

test("image QC detects supported image formats and rejects unknown bytes", () => {
  assert.equal(detectImageMimeType(new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a,0,0,0,0])), "image/png");
  assert.equal(detectImageMimeType(new Uint8Array([0xff,0xd8,0xff,0,0,0,0,0,0,0,0,0])), "image/jpeg");
  assert.equal(detectImageMimeType(new Uint8Array([0x52,0x49,0x46,0x46,0,0,0,0,0x57,0x45,0x42,0x50])), "image/webp");
  assert.throws(() => detectImageMimeType(new Uint8Array([1,2,3,4,5,6,7,8,9,10,11,12])), /supports PNG, JPEG and WEBP/);
});

test("HTTP 524 is treated as a retryable vision provider failure", () => {
  assert.equal(isRetryableVisionStatus(524), true);
  assert.equal(isRetryableVisionStatus(400), false);
});

test("scene Image QC calls the dedicated vision supervisor and parses its JSON review", async () => {
  const bytes = makePngFixture();
  let requestUrl, requestBody;
  const result = await reviewGeneratedImage({
    IMAGE_WORKER: { fetch: async (url, init) => {
      requestUrl = url;
      requestBody = JSON.parse(init.body);
      return Response.json({
        answer: '{"pass":true,"issues":[],"correction_prompt":"","confidence":0.91}',
        model: "@cf/moondream/moondream3.1-9B-A2B",
        provider: "Cloudflare Workers AI Moondream 3.1"
      });
    } }
  }, bytes, { scene: 2, image_prompt: "A girl in a rainy classroom" }, ["Mira: long dark hair, cream kurta"]);
  assert.equal(requestUrl, "https://image-worker/inspect-scene");
  assert.equal(requestBody.mime_type, "image/png");
  assert.match(requestBody.qc_prompt, /rainy classroom/);
  assert.match(requestBody.qc_prompt, /long dark hair/);
  assert.equal(result.pass, true);
  assert.equal(result.review_mode, "vision_ai");
  assert.equal(result.model, "@cf/moondream/moondream3.1-9B-A2B");
});

test("scene Image QC fails closed when the visual worker is unavailable", async () => {
  await assert.rejects(
    reviewGeneratedImage({}, makePngFixture(), { scene: 1 }, []),
    (error) => error.retryable === true && error.code === "scene_visual_qc_worker_unavailable"
  );
});

test("scene Image QC never falls back to structural-only approval on a provider outage", async () => {
  const response = await reviewGeneratedImage({
    IMAGE_WORKER: { fetch: async () => Response.json({ error: "image_generation_failed" }, { status: 502 }) }
  }, makePngFixture(), { scene: 1 }, []).catch((error) => error);
  assert.equal(response.retryable, true);
  assert.equal(response.status, 502);
});

test("scene Image QC maps free Neuron exhaustion into a retryable quota signal", async () => {
  const response = await reviewGeneratedImage({
    IMAGE_WORKER: { fetch: async () => Response.json({
      error: "workers_ai_daily_neuron_limit",
      quota: { limit_neurons_per_day: 10000, reset_policy: "00:00 UTC" }
    }, { status: 429 }) }
  }, makePngFixture(), { scene: 1 }, []).catch((error) => error);
  assert.equal(response.retryable, true);
  assert.equal(response.code, "workers_ai_daily_neuron_limit");
  assert.equal(response.quota.limit_neurons_per_day, 10000);
});
