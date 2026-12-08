import test from "node:test";
import assert from "node:assert/strict";
import { buildStructuralImageReview, detectImageMimeType, reviewGeneratedImage, isRetryableVisionStatus } from "../src/image_quality.js";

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

test("scene image review fails closed instead of treating structural validation as visual QC", async () => {
  await assert.rejects(
    () => reviewGeneratedImage({}, makePngFixture(), { scene: 1 }, []),
    (error) => error.code === "SCENE_VISUAL_QC_UNAVAILABLE" && error.status === 503
  );
});

test("scene image review does not silently skip visual QC when an image worker exists", async () => {
  let called = false;
  await assert.rejects(
    () => reviewGeneratedImage({
      IMAGE_WORKER: { fetch: async () => { called = true; throw new Error("not configured"); } }
    }, makePngFixture(), { scene: 1 }, []),
    (error) => error.code === "SCENE_VISUAL_QC_UNAVAILABLE"
  );
  assert.equal(called, false);
});

test("HTTP 524 retry classification remains available for other image worker operations", () => {
  assert.equal(isRetryableVisionStatus(524), true);
  assert.equal(isRetryableVisionStatus(400), false);
});
