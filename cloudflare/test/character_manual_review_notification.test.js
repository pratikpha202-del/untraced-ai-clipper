import test from "node:test";
import assert from "node:assert/strict";
import { handleCharacterAssetStageEvent } from "../src/character_asset_storage.js";

const PROJECT_ID = "project_1234567890123456";
const USER_ID = "123456789";
const TEST_OAUTH_SECRET = "test-private-oauth-secret";
const TOKEN = [...new Uint8Array(await crypto.subtle.digest(
  "SHA-256",
  new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + TEST_OAUTH_SECRET)
))].map((byte) => byte.toString(16).padStart(2, "0")).join("");

test("manual-review cleanup failure preserves and sends the saved QC report without touching scenes", async (t) => {
  const qcReport = {
    character_id: "mira",
    defects: ["left hand has incorrect anatomy"],
    correction_instructions: ["regenerate left_hand only"],
    checks: { identity_match: "pass", anatomy_and_proportions: "fail" }
  };
  const sceneCheckpoint = { scene: 1, drive_file_id: "scene-drive-id", qc: { status: "passed" } };
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: {
      character_bible: { characters: [{ id: "mira", name: "Mira" }] },
      scenes: [structuredClone(sceneCheckpoint)],
      character_assets: { mira: { status: "manual_review", reference: { drive_file_id: "reference-id" } } },
      character_asset_generation: {
        status: "manual_review",
        character_id: "mira",
        last_error: "Visual QC did not approve the generated rig.",
        visual_qc_report: qcReport
      }
    },
    images: { qc: { status: "passed" } },
    telegram_status: { chat_id: 123456, message_id: 789 }
  };
  let persisted;
  let telegramText = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (_url, options) => {
    telegramText = JSON.parse(options.body).text;
    return new Response(JSON.stringify({ ok: true, result: { message_id: 789 } }), {
      status: 200, headers: { "content-type": "application/json" }
    });
  };
  t.after(() => { globalThis.fetch = originalFetch; });

  const env = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
    TELEGRAM_BOT_TOKEN: "telegram-test-token",
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            if (sql.startsWith("SELECT")) {
              return { first: async () => ({ user_id: USER_ID, project_json: JSON.stringify(project) }) };
            }
            return { run: async () => { persisted = JSON.parse(values[1]); return { success: true }; } };
          }
        };
      }
    }
  };
  const request = new Request("https://worker/internal/character-asset-event", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({
      project_id: PROJECT_ID, user_id: USER_ID, event: "failed",
      error: "cleanup failed after QC manual review"
    })
  });

  const response = await handleCharacterAssetStageEvent(request, env);
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "manual_review");
  assert.equal(persisted.production.character_asset_generation.status, "manual_review");
  assert.deepEqual(persisted.production.character_asset_generation.visual_qc_report, qcReport);
  assert.equal(persisted.production.character_assets.mira.reference.drive_file_id, "reference-id");
  assert.deepEqual(persisted.production.scenes, [sceneCheckpoint]);
  assert.match(telegramText, /left hand has incorrect anatomy/);
  assert.match(telegramText, /regenerate left_hand only/);
  assert.match(telegramText, /anatomy_and_proportions: fail/);
  assert.match(telegramText, /69 QC-approved scene images are preserved/);
  assert.match(telegramText, /Rendering remains blocked/);
});
