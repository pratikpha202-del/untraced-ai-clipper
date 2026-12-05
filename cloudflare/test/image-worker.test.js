import test from "node:test";
import assert from "node:assert/strict";
import { handleImageWorkerRequest } from "../src/image-worker.js";

test("image worker rejects requests outside its internal generate endpoint", async () => {
  const response = await handleImageWorkerRequest(new Request("https://image-worker/", { method: "GET" }), {});
  assert.equal(response.status, 404);
});

test("image worker validates prompt before calling Workers AI", async () => {
  let called = false;
  const response = await handleImageWorkerRequest(new Request("https://image-worker/generate", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ prompt: " " })
  }), { AI: { run: async () => { called = true; return { image: "abc" }; } } });
  assert.equal(response.status, 400);
  assert.equal(called, false);
});

test("image worker runs one FLUX generation in its own invocation", async () => {
  let args;
  const response = await handleImageWorkerRequest(new Request("https://image-worker/generate", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ prompt: "A cinematic anime scene", steps: 99 })
  }), { AI: { run: async (...values) => { args = values; return { image: "base64-image" }; } } });
  assert.equal(response.status, 200);
  assert.deepEqual(args, ["@cf/black-forest-labs/flux-1-schnell", { prompt: "A cinematic anime scene", steps: 4 }]);
  assert.deepEqual(await response.json(), { image: "base64-image" });
});
