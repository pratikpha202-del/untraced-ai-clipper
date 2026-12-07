import test from "node:test";
import assert from "node:assert/strict";
import { handleCharacterRigVisualQcRequest } from "../src/character_asset_qc.js";

const TEST_OAUTH_SECRET = "test-private-oauth-secret";
const TOKEN = [...new Uint8Array(await crypto.subtle.digest(
  "SHA-256",
  new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + TEST_OAUTH_SECRET)
))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const PROJECT_ID = "project_1234567890123456";
const USER_ID = "123456789";
const PROJECT = {
  owner_user_id: USER_ID,
  script: { status: "approved" },
  images: { qc: { status: "passed" } },
  production: {
    character_bible: {
      visual_style: "2D anime",
      characters: [{ id: "mira", name: "Mira", face_and_hair: "long dark hair", fixed_costume: "cream kurta" }]
    },
    character_assets: {
      mira: {
        reference: { drive_file_id: "ref-drive-id" },
        rig_parts: Object.fromEntries([
          "head", "torso", "left_upper_arm", "left_lower_arm", "left_hand",
          "right_upper_arm", "right_lower_arm", "right_hand",
          "left_upper_leg", "left_lower_leg", "left_foot",
          "right_upper_leg", "right_lower_leg", "right_foot", "eyes", "mouth"
        ].map((part) => [part, { drive_file_id: "drive-" + part }]))
      }
    },
    scenes: [{ scene: 1, drive_file_id: "scene-drive-id", qc: { status: "passed" } }]
  }
};
function request(body, token = TOKEN) {
  return new Request("https://worker/internal/inspect-character-rig", {
    method: "POST",
    headers: { authorization: "Bearer " + token, "content-type": "application/json" },
    body: JSON.stringify({
      project_id: PROJECT_ID, user_id: USER_ID, character_id: "mira",
      contact_sheet_base64: "a".repeat(120), mime_type: "image/jpeg", ...body
    })
  });
}
function envFor({ owner = USER_ID, project = PROJECT, workerResponse } = {}) {
  const workerCalls = [];
  const env = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
    DB: { prepare() { return { bind() { return { first: async () => ({
      user_id: owner, project_json: JSON.stringify(project)
    }) }; } }; } },
    IMAGE_WORKER: { fetch: async (url, options) => {
      workerCalls.push({ url, body: JSON.parse(options.body) });
      return workerResponse || Response.json({ answer: '{"status":"pass"}' });
    } }
  };
  return { env, workerCalls };
}

test("character visual QC rejects unauthenticated requests", async () => {
  const { env, workerCalls } = envFor();
  const response = await handleCharacterRigVisualQcRequest(request({}, ""), env);
  assert.equal(response.status, 401);
  assert.equal(workerCalls.length, 0);
});

test("character visual QC checks owner and approved scene QC before inference", async () => {
  const { env, workerCalls } = envFor({ owner: "987654321" });
  const response = await handleCharacterRigVisualQcRequest(request({}), env);
  assert.equal(response.status, 403);
  assert.equal(workerCalls.length, 0);
});

test("character visual QC uses only the private Image Worker binding after all checkpoints exist", async () => {
  const { env, workerCalls } = envFor();
  const response = await handleCharacterRigVisualQcRequest(request({}), env);
  assert.equal(response.status, 200);
  assert.equal(workerCalls.length, 1);
  assert.equal(workerCalls[0].url, "https://image-worker/inspect-character-rig");
  assert.equal(workerCalls[0].body.character_name, "Mira");
  assert.equal(workerCalls[0].body.mime_type, "image/jpeg");
  assert.equal(workerCalls[0].body.contact_sheet_base64, "a".repeat(120));
  assert.match(workerCalls[0].body.identity_summary, /long dark hair/);
  assert.equal((await response.json()).answer, '{"status":"pass"}');
});

test("character visual QC refuses incomplete private Drive rig checkpoints", async () => {
  const project = structuredClone(PROJECT);
  delete project.production.character_assets.mira.rig_parts.mouth;
  const { env, workerCalls } = envFor({ project });
  const response = await handleCharacterRigVisualQcRequest(request({}), env);
  assert.equal(response.status, 409);
  assert.equal(workerCalls.length, 0);
});

test("character visual QC forwards the daily free Neuron pause without fallback", async () => {
  const { env } = envFor({ workerResponse: Response.json({
    error: "workers_ai_daily_neuron_limit"
  }, { status: 429 }) });
  const response = await handleCharacterRigVisualQcRequest(request({}), env);
  assert.equal(response.status, 429);
  assert.equal((await response.json()).error, "workers_ai_daily_neuron_limit");
});
