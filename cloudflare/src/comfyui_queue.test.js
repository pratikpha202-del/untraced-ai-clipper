import test from "node:test";
import assert from "node:assert/strict";
import { handleComfyuiQueueRequest } from "./comfyui_queue.js";

test("ComfyUI queue endpoints are not exposed without a worker token", async () => {
  const request = new Request("https://worker.example/internal/comfyui/claim");
  const response = await handleComfyuiQueueRequest(request, { DB: {} });
  assert.equal(response.status, 401);
  assert.deepEqual(await response.json(), { error: "unauthorized" });
});

test("ComfyUI queue rejects a mismatched worker token", async () => {
  const request = new Request("https://worker.example/internal/comfyui/claim", {
    headers: { authorization: "Bearer wrong-token" }
  });
  const response = await handleComfyuiQueueRequest(request, {
    COMFYUI_WORKER_TOKEN: "correct-token", DB: {}
  });
  assert.equal(response.status, 401);
});

test("ComfyUI queue handler leaves unrelated routes untouched", async () => {
  const request = new Request("https://worker.example/health");
  assert.equal(await handleComfyuiQueueRequest(request, {}), null);
});

test("authenticated unknown ComfyUI route returns 404", async () => {
  const request = new Request("https://worker.example/internal/comfyui/not-a-route", {
    headers: { authorization: "Bearer correct-token" }
  });
  const response = await handleComfyuiQueueRequest(request, {
    COMFYUI_WORKER_TOKEN: "correct-token", DB: {}
  });
  assert.equal(response.status, 404);
});
