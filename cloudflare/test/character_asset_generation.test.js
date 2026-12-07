import test from "node:test";
import assert from "node:assert/strict";
import { handleCharacterAssetGenerationRequest } from "../src/character_asset_generation.js";

const TEST_OAUTH_SECRET = "test-private-oauth-secret";
const TOKEN = [...new Uint8Array(await crypto.subtle.digest(
  "SHA-256",
  new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + TEST_OAUTH_SECRET)
))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const PROJECT_ID = "project_1234567890123456";
const USER_ID = "123456789";
const PROJECT = {
  script: { status: "approved" },
  images: { qc: { status: "passed" } },
  production: { scenes: [{ scene: 1, prompt: "A scene", drive_file_id: "scene-drive-id", qc: { status: "passed" } }] }
};
function request(body, token = TOKEN) {
  return new Request("https://worker/internal/generate-character-asset", {
    method: "POST",
    headers: { authorization: "Bearer " + token, "content-type": "application/json" },
    body: JSON.stringify({ project_id: PROJECT_ID, user_id: USER_ID, prompt: "Draw the locked character", ...body })
  });
}
function envFor({ owner = USER_ID, project = PROJECT, workerResponse } = {}) {
  let workerCalls = [];
  const env = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
    DB: { prepare(sql) { return { bind(id) { return { first: async () => id === PROJECT_ID ? {
      user_id: owner, project_json: JSON.stringify(project)
    } : null }; } }; } },
    IMAGE_WORKER: { fetch: async (url, options) => {
      workerCalls.push({ url, options, body: JSON.parse(options.body) });
      return workerResponse || Response.json({ image: "encoded-png" });
    } }
  };
  return { env, workerCalls };
}

test("character asset generation rejects unauthenticated runner calls", async () => {
  const { env, workerCalls } = envFor();
  const response = await handleCharacterAssetGenerationRequest(request({}, ""), { ...env, RENDER_RUNNER_TOKEN: TOKEN });
  assert.equal(response.status, 401);
  assert.equal(workerCalls.length, 0);
});

test("character asset generation verifies project ownership before Workers AI use", async () => {
  const { env, workerCalls } = envFor({ owner: "987654321" });
  const response = await handleCharacterAssetGenerationRequest(request({}), env);
  assert.equal(response.status, 403);
  assert.equal(workerCalls.length, 0);
});

test("character reference request is proxied only through the private Image Worker binding", async () => {
  const { env, workerCalls } = envFor();
  const response = await handleCharacterAssetGenerationRequest(request({
    reference_image_base64: "cG5n",
    reference_mime_type: "image/png"
  }), env);
  assert.equal(response.status, 200);
  assert.equal(workerCalls.length, 1);
  assert.equal(workerCalls[0].url, "https://image-worker/generate-reference");
  assert.equal(workerCalls[0].body.reference_image_base64, "cG5n");
  assert.deepEqual(await response.json(), { image: "encoded-png", provider: "flux-2-klein-4b" });
});

test("canonical character reference generation is allowed before scene images exist", async () => {
  const pendingProject = {
    script: { status: "approved" },
    images: { qc: { status: "not_started" } },
    production: { scenes: [] }
  };
  const { env, workerCalls } = envFor({ project: pendingProject });
  const response = await handleCharacterAssetGenerationRequest(request({}), env);
  assert.equal(response.status, 200);
  assert.equal(workerCalls.length, 1);
  assert.equal(workerCalls[0].url, "https://image-worker/generate");
});

test("rig image generation remains blocked until scene images pass private Drive QC", async () => {
  const pendingProject = {
    script: { status: "approved" },
    images: { qc: { status: "in_progress" } },
    production: { scenes: [{ scene: 1, drive_file_id: "scene-drive-id", qc: { status: "pending" } }] }
  };
  const { env, workerCalls } = envFor({ project: pendingProject });
  const response = await handleCharacterAssetGenerationRequest(request({
    reference_image_base64: "cG5n",
    reference_mime_type: "image/png"
  }), env);
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "project_scene_images_not_fully_qc_approved_in_private_drive");
  assert.equal(workerCalls.length, 0);
});

test("canonical reference generation uses the existing image-only route", async () => {
  const { env, workerCalls } = envFor();
  const response = await handleCharacterAssetGenerationRequest(request({}), env);
  assert.equal(response.status, 200);
  assert.equal(workerCalls[0].url, "https://image-worker/generate");
  assert.deepEqual(workerCalls[0].body, { prompt: "Draw the locked character" });
});

test("character asset generation forwards the dedicated free quota pause response", async () => {
  const { env } = envFor({ workerResponse: Response.json({
    error: "workers_ai_daily_neuron_limit"
  }, { status: 429 }) });
  const response = await handleCharacterAssetGenerationRequest(request({}), env);
  assert.equal(response.status, 429);
  assert.equal((await response.json()).error, "workers_ai_daily_neuron_limit");
});

test("character asset generation refuses projects before script approval", async () => {
  const { env, workerCalls } = envFor({ project: { script: { status: "draft" }, production: { scenes: [{ scene: 1 }] } } });
  const response = await handleCharacterAssetGenerationRequest(request({}), env);
  assert.equal(response.status, 409);
  assert.equal(workerCalls.length, 0);
});
