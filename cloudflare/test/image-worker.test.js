import test from "node:test";
import assert from "node:assert/strict";
import { handleImageWorkerRequest } from "../src/image-worker.js";

const REFERENCE_PNG = "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAAJ0lEQVR4nO3NMQEAAAjDMMC/52ECvlRA00lSj83nHAAAAAAAAOCuBRctBCzRpB8qAAAAAElFTkSuQmCC";
const jsonRequest = (path, body) => new Request("https://image-worker" + path, {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body)
});
const referenceBody = (extra = {}) => ({
  prompt: "Keep the same anime character identity",
  reference_image_base64: REFERENCE_PNG,
  reference_mime_type: "image/png",
  ...extra
});

test("image worker rejects requests outside its internal generation endpoints", async () => {
  const response = await handleImageWorkerRequest(new Request("https://image-worker/", { method: "GET" }), {});
  assert.equal(response.status, 404);
});

test("image worker validates prompt before calling Workers AI", async () => {
  let called = false;
  const response = await handleImageWorkerRequest(jsonRequest("/generate", { prompt: " " }), {
    AI: { run: async () => { called = true; return { image: "abc" }; } }
  });
  assert.equal(response.status, 400);
  assert.equal(called, false);
});

test("image worker preserves the existing FLUX Schnell scene-image route", async () => {
  let args;
  const response = await handleImageWorkerRequest(jsonRequest("/generate", {
    prompt: "A cinematic anime scene", steps: 99
  }), { AI: { run: async (...values) => { args = values; return { image: "base64-image" }; } } });
  assert.equal(response.status, 200);
  assert.deepEqual(args, ["@cf/black-forest-labs/flux-1-schnell", {
    prompt: "A cinematic anime scene", steps: 4
  }]);
  assert.deepEqual(await response.json(), { image: "base64-image" });
});

test("reference generation sends the canonical PNG as multipart input to FLUX.2 Klein", async () => {
  let model, options;
  const response = await handleImageWorkerRequest(jsonRequest("/generate-reference", referenceBody()), {
    AI: { run: async (...args) => {
      [model, options] = args;
      return { image: "generated-image" };
    } }
  });
  assert.equal(response.status, 200);
  assert.equal(model, "@cf/black-forest-labs/flux-2-klein-4b");
  assert.equal(options.multipart.contentType.startsWith("multipart/form-data; boundary="), true);
  const multipart = new Response(options.multipart.body, {
    headers: { "content-type": options.multipart.contentType }
  });
  const form = await multipart.formData();
  assert.equal(form.get("prompt"), "Keep the same anime character identity");
  assert.equal(form.get("width"), "512");
  assert.equal(form.get("height"), "512");
  const reference = form.get("input_image_0");
  assert.equal(reference.type, "image/png");
  const referenceBytes = new Uint8Array(await reference.arrayBuffer());
  let referenceBinary = "";
  for (const byte of referenceBytes) referenceBinary += String.fromCharCode(byte);
  assert.equal(btoa(referenceBinary), REFERENCE_PNG);
  assert.deepEqual(await response.json(), { image: "generated-image" });
});

test("reference generation rejects unsupported or malformed images before provider use", async () => {
  let called = false;
  for (const body of [
    referenceBody({ reference_mime_type: "image/gif" }),
    referenceBody({ reference_image_base64: btoa("not-png") })
  ]) {
    const response = await handleImageWorkerRequest(jsonRequest("/generate-reference", body), {
      AI: { run: async () => { called = true; return { image: "x" }; } }
    });
    assert.equal(response.status, 400);
  }
  assert.equal(called, false);
});

test("reference generation rejects dimensions at or above the documented 512px limit", async () => {
  const tooWideBytes = Uint8Array.from(atob(REFERENCE_PNG), (character) => character.charCodeAt(0));
  tooWideBytes[16] = 0;
  tooWideBytes[17] = 0;
  tooWideBytes[18] = 2;
  tooWideBytes[19] = 0;
  let tooWideBinary = "";
  for (const byte of tooWideBytes) tooWideBinary += String.fromCharCode(byte);
  const tooWidePng = btoa(tooWideBinary);
  const response = await handleImageWorkerRequest(jsonRequest("/generate-reference", referenceBody({
    reference_image_base64: tooWidePng
  })), { AI: { run: async () => ({ image: "x" }) } });
  assert.equal(response.status, 400);
});

test("both generation routes return the dedicated free Neuron exhaustion pause signal", async () => {
  for (const path of ["/generate", "/generate-reference"]) {
    const body = path === "/generate" ? { prompt: "A scene" } : referenceBody({ prompt: "A rig part" });
    const response = await handleImageWorkerRequest(jsonRequest(path, body), {
      AI: { run: async () => { throw new Error("AiError: you have used up your daily free allocation of 10,000 neurons"); } }
    });
    assert.equal(response.status, 429);
    assert.equal((await response.json()).error, "workers_ai_daily_neuron_limit");
  }
});

test("image worker does not misclassify unrelated provider errors as free Neuron exhaustion", async () => {
  const response = await handleImageWorkerRequest(jsonRequest("/generate", { prompt: "A scene" }), {
    AI: { run: async () => { throw new Error("temporary provider outage"); } }
  });
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), { error: "image_generation_failed" });
});
