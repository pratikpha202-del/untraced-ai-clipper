import test from "node:test";
import assert from "node:assert/strict";
import { handleAnimationCheckpoint } from "../src/animation_checkpoint.js";
import { createScriptVersion } from "../src/department_checkpoints.js";

const SECRET = "test-private-oauth-secret";
const TOKEN = [...new Uint8Array(await crypto.subtle.digest(
  "SHA-256", new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + SECRET)
))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const SCRIPT = "Approved animation checkpoint script";
const PROJECT_ID = "project_1234567890123456";
const USER_ID = "123456789";

function makeEnv(owner = USER_ID) {
  const saved = [];
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    files: { "scripts/narration.txt": SCRIPT }
  };
  return {
    saved,
    env: {
      GOOGLE_OAUTH_CLIENT_SECRET: SECRET,
      DB: {
        prepare(sql) {
          return {
            bind(...args) {
              if (sql.startsWith("SELECT user_id, project_json")) {
                return { first: async () => ({ user_id: owner, project_json: JSON.stringify(project) }) };
              }
              return { run: async () => { saved.push(args); return { success: true }; } };
            }
          };
        }
      }
    }
  };
}

function request(body, token = TOKEN) {
  return new Request("https://worker/internal/animation-checkpoint", {
    method: "POST",
    headers: { authorization: "Bearer " + token, "content-type": "application/json" },
    body: JSON.stringify(body)
  });
}

test("animation checkpoint requires the render token", async () => {
  const { env } = makeEnv();
  const response = await handleAnimationCheckpoint(request({}, "wrong"), env);
  assert.equal(response.status, 401);
});

test("animation checkpoint stores the owned manifest under the exact approved script version", async () => {
  const { env, saved } = makeEnv();
  const scriptVersion = await createScriptVersion(SCRIPT);
  const animationProject = { scenes: [{ scene: 1, sprites: [] }] };
  const response = await handleAnimationCheckpoint(request({
    project_id: PROJECT_ID, user_id: USER_ID, script_version: scriptVersion,
    animation_project: animationProject, animation_drive_assets: { "characters/mira/head.png": { sha256: "a".repeat(64) } }
  }), env);
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.equal(body.ok, true);
  assert.equal(body.scene_count, 1);
  assert.equal(saved.length, 1);
  assert.equal(saved[0][2], "animation");
  assert.equal(saved[0][3], "owned-animation-manifest");
});

test("animation checkpoint rejects stale script versions and wrong project owners", async () => {
  const { env } = makeEnv();
  const base = { project_id: PROJECT_ID, user_id: USER_ID, script_version: "f".repeat(64),
    animation_project: { scenes: [{ scene: 1 }] }, animation_drive_assets: {} };
  const stale = await handleAnimationCheckpoint(request(base), env);
  assert.equal(stale.status, 409);
  const { env: wrongOwnerEnv } = makeEnv("987654321");
  const wrongOwner = await handleAnimationCheckpoint(request({
    ...base, script_version: await createScriptVersion(SCRIPT)
  }), wrongOwnerEnv);
  assert.equal(wrongOwner.status, 403);
});
