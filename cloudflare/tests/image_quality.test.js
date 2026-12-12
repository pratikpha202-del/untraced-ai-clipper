import test from "node:test";
import assert from "node:assert/strict";
import { buildImageQualityPrompt, buildStructuralImageReview, detectImageMimeType, reviewGeneratedImage, isRetryableVisionStatus } from "../src/image_quality.js";

function makePngFixture() {
  const bytes = new Uint8Array(8192);
  bytes.set([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a], 0);
  bytes.set([0x49,0x48,0x44,0x52], 12);
  const view = new DataView(bytes.buffer);
  view.setUint32(16, 1024);
  view.setUint32(20, 1024);
  return bytes;
}

test("basic image validation checks supported formats, size and dimensions", () => {
  const result = buildStructuralImageReview(makePngFixture());
  assert.equal(result.pass, true);
  assert.equal(result.review_mode, "structural_only");
  assert.equal(result.visual_review_skipped, true);
  assert.equal(detectImageMimeType(new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a,0,0,0,0])), "image/png");
  assert.equal(detectImageMimeType(new Uint8Array([0xff,0xd8,0xff,0,0,0,0,0,0,0,0,0])), "image/jpeg");
  assert.equal(detectImageMimeType(new Uint8Array([0x52,0x49,0x46,0x46,0,0,0,0,0x57,0x45,0x42,0x50])), "image/webp");
  assert.throws(() => detectImageMimeType(new Uint8Array([1,2,3,4,5,6,7,8,9,10,11,12])), /supports PNG, JPEG and WEBP/);
});

test("background-only visual QC does not require characters and rejects people in the plate", () => {
  const prompt = buildImageQualityPrompt({
    scene: 7, image_role: "background_only",
    location: "Takshashila University courtyard",
    image_prompt: "An empty ancient university courtyard at sunrise"
  }, []);
  assert.match(prompt, /No character is expected/);
  assert.match(prompt, /Reject any visible person/);
  assert.match(prompt, /Do not penalize the image for having no characters/);
  assert.doesNotMatch(prompt, /Locked character references/);
});

test("preview-first image review performs structural validation and defers visual QC", async () => {
  const review = await reviewGeneratedImage({}, makePngFixture(), { scene: 1 }, []);
  assert.equal(review.pass, true);
  assert.equal(review.review_mode, "structural_only");
  assert.equal(review.visual_review_skipped, true);
});


test("scene image review sends image and locked scene brief to the independent Moondream worker", async () => {
  let requestUrl, request;
  const env = {
    PREVIEW_FIRST_QC_DEFERRED: "false",
    IMAGE_WORKER: {
      fetch: async (url, init) => {
        requestUrl = url;
        request = JSON.parse(init.body);
        return Response.json({
          answer: JSON.stringify({ pass: true, issues: [], correction_prompt: "", confidence: 0.94 }),
          model: "@cf/moondream/moondream3.1-9B-A2B",
          provider: "Cloudflare Workers AI Moondream 3.1"
        });
      }
    }
  };
  const review = await reviewGeneratedImage(env, makePngFixture(), {
    scene: 3, image_prompt: "A girl opens an old door in a rainy house", location: "abandoned house"
  }, ["Mira: long black hair, red coat"]);
  assert.equal(requestUrl, "https://image-worker/inspect-scene");
  assert.equal(request.mime_type, "image/png");
  assert.equal(typeof request.image_base64, "string");
  assert.match(request.qc_prompt, /Scene 3/);
  assert.match(request.qc_prompt, /long black hair, red coat/);
  assert.equal(review.pass, true);
  assert.equal(review.review_mode, "vision_ai");
  assert.equal(review.visual_review_skipped, false);
  assert.equal(review.model, "@cf/moondream/moondream3.1-9B-A2B");
});

test("scene image review fails closed when independent visual QC rejects the image", async () => {
  const env = {
    PREVIEW_FIRST_QC_DEFERRED: "false",
    IMAGE_WORKER: {
      fetch: async () => Response.json({
        answer: JSON.stringify({
          pass: false, issues: ["wrong character outfit"],
          correction_prompt: "Restore the locked red coat", confidence: 0.91
        }),
        model: "moondream", provider: "Workers AI"
      })
    }
  };
  const review = await reviewGeneratedImage(env, makePngFixture(), { scene: 1 }, ["Mira"]);
  assert.equal(review.pass, false);
  assert.deepEqual(review.issues, ["wrong character outfit"]);
  assert.equal(review.review_mode, "vision_ai");
});

test("scene image review reports missing vision binding as a hard blocker", async () => {
  await assert.rejects(
    () => reviewGeneratedImage({ PREVIEW_FIRST_QC_DEFERRED: "false" }, makePngFixture(), { scene: 1 }, []),
    (error) => error.code === "SCENE_VISUAL_QC_UNAVAILABLE" && error.status === 503
  );
});

test("HTTP 524 retry classification remains available for other image worker operations", () => {
  assert.equal(isRetryableVisionStatus(524), true);
  assert.equal(isRetryableVisionStatus(400), false);
});
