import test from "node:test";
import assert from "node:assert/strict";
import {
  handleCharacterAssetUpload,
  handleCharacterAssetDownload,
  handleSceneImageDownload,
  handleCharacterAssetStageEvent,
  restoreCharacterAssetCheckpoints,
  persistCharacterAssetCheckpoint,
  REQUIRED_CHARACTER_RIG_PARTS,
  reconcileCharacterAssetDriveCheckpoints
} from "../src/character_asset_storage.js";

const TEST_OAUTH_SECRET = "test-private-oauth-secret";
const TOKEN = [...new Uint8Array(await crypto.subtle.digest(
  "SHA-256",
  new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + TEST_OAUTH_SECRET)
))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
const PROJECT_ID = "project_1234567890123456";
const USER_ID = "123456789";
const CHARACTER_ID = "mira";
const BIBLE = { characters: [{ id: CHARACTER_ID, name: "Mira" }] };

function png(colorType = 6) {
  const bytes = new Uint8Array(33);
  bytes.set([137, 80, 78, 71, 13, 10, 26, 10], 0);
  bytes.set([0, 0, 0, 13], 8);
  bytes.set([73, 72, 68, 82], 12);
  const view = new DataView(bytes.buffer);
  view.setUint32(16, 128);
  view.setUint32(20, 128);
  bytes[24] = 8;
  bytes[25] = colorType;
  return bytes;
}

async function sha(bytes) {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function uploadRequest({ type = "reference", name = "character_reference", bytes = png(), mime = "image/png", token = TOKEN, generationMode = "" } = {}) {
  const form = new FormData();
  form.set("project_id", PROJECT_ID);
  form.set("user_id", USER_ID);
  form.set("character_id", CHARACTER_ID);
  form.set("asset_type", type);
  form.set("asset_name", name);
  form.set("sha256", await sha(bytes));
  if (generationMode) form.set("generation_mode", generationMode);
  form.set("file", new File([bytes], name + (type === "manifest" ? ".json" : ".png"), { type: mime }));
  return new Request("https://worker/internal/character-asset", {
    method: "POST", headers: { authorization: token ? "Bearer " + token : "" }, body: form
  });
}

function rigEntries() {
  const parents = {
    torso: null, head: "torso", eyes: "head", mouth: "head",
    left_shoulder_anchor: "torso", right_shoulder_anchor: "torso",
    left_hip_anchor: "torso", right_hip_anchor: "torso",
    left_upper_arm: "left_shoulder_anchor", left_lower_arm: "left_upper_arm", left_hand: "left_lower_arm",
    right_upper_arm: "right_shoulder_anchor", right_lower_arm: "right_upper_arm", right_hand: "right_lower_arm",
    left_upper_leg: "left_hip_anchor", left_lower_leg: "left_upper_leg", left_foot: "left_lower_leg",
    right_upper_leg: "right_hip_anchor", right_lower_leg: "right_upper_leg", right_foot: "right_lower_leg"
  };
  const anchorIds = ["left_shoulder_anchor", "right_shoulder_anchor", "left_hip_anchor", "right_hip_anchor"];
  const ids = [...REQUIRED_CHARACTER_RIG_PARTS, ...anchorIds];
  return ids.map((id) => ({
    id, asset: anchorIds.includes(id) ? "torso.png" : id + ".png",
    parent: parents[id], x: 0, y: 0, scale: 1, opacity: 1, pivot: [0, 0],
    ...(anchorIds.includes(id) ? { constraints: { helper_anchor: true } } : {})
  }));
}

function visualQc() {
  return { status: "skipped", reason: "disabled_by_user", automated: false };
}

function ikChains() {
  return [
    { id: "left_arm", root_part: "left_shoulder_anchor", upper_part: "left_upper_arm", lower_part: "left_lower_arm",
      upper_length: 50, lower_length: 45, bend_direction: 1, target: { space: "root_local", x: 0, y: 84 } },
    { id: "right_arm", root_part: "right_shoulder_anchor", upper_part: "right_upper_arm", lower_part: "right_lower_arm",
      upper_length: 50, lower_length: 45, bend_direction: -1, target: { space: "root_local", x: 0, y: 95 } },
    { id: "left_leg", root_part: "left_hip_anchor", upper_part: "left_upper_leg", lower_part: "left_lower_leg",
      upper_length: 70, lower_length: 65, bend_direction: 1, target: { space: "root_local", x: 0, y: 118.8 } },
    { id: "right_leg", root_part: "right_hip_anchor", upper_part: "right_upper_leg", lower_part: "right_lower_leg",
      upper_length: 70, lower_length: 65, bend_direction: -1, target: { space: "root_local", x: 0, y: 135 } }
  ];
}

function env(project = { owner_user_id: USER_ID, script: { status: "approved" }, production: { character_bible: BIBLE } }, owner = USER_ID) {
  const savedProject = structuredClone(project);
  savedProject.images = savedProject.images || { qc: { status: "passed" } };
  savedProject.images.qc = savedProject.images.qc || { status: "passed" };
  savedProject.production = savedProject.production || {};
  savedProject.production.scenes = savedProject.production.scenes || [
    { scene: 1, drive_file_id: "scene-drive-id", qc: { status: "passed" } }
  ];
  return {
    __TEST_DRIVE_ASSET_INVENTORY: [],
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
    DB: { prepare(sql) { return { bind() { return {
      first: async () => ({ user_id: owner, project_json: JSON.stringify(savedProject) }),
      all: async () => ({ results: [] }),
      run: async () => ({ success: true })
    }; } }; } }
  };
}

test("manifest prerequisite reconciliation restores missing D1 rig records from verified private Drive metadata", () => {
  const project = {
    production: {
      character_assets: {
        [CHARACTER_ID]: {
          status: "in_progress",
          reference: { drive_file_id: "stale-reference", sha256: "c".repeat(64) },
          rig_parts: { head: { drive_file_id: "stale-head", sha256: "d".repeat(64) } }
        }
      }
    }
  };
  const referenceSha = "a".repeat(64);
  const partShas = Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((part, index) => [
    part, String(index + 1).repeat(64)
  ]));
  const properties = (assetType, assetName, sha256) => ({
    untraced_project_id: PROJECT_ID,
    untraced_character_id: CHARACTER_ID,
    untraced_asset_type: assetType,
    untraced_asset_name: assetName,
    untraced_sha256: sha256
  });
  const files = [
    { id: "drive-reference", name: "reference.png", size: "100", mimeType: "image/png",
      appProperties: properties("reference", "character_reference", referenceSha) },
    ...REQUIRED_CHARACTER_RIG_PARTS.map((part) => ({
      id: "drive-" + part, name: part + ".png", size: "100", mimeType: "image/png",
      appProperties: properties("rig_part", part, partShas[part])
    }))
  ];
  const manifest = {
    reference_sha256: referenceSha,
    assets: REQUIRED_CHARACTER_RIG_PARTS.map((id) => ({ id, sha256: partShas[id] }))
  };
  const result = reconcileCharacterAssetDriveCheckpoints(project, PROJECT_ID, CHARACTER_ID, manifest, files);
  assert.equal(result.referenceMissing, false);
  assert.deepEqual(result.missingParts, []);
  assert.equal(result.checkpoint.reference.drive_file_id, "drive-reference");
  assert.equal(result.checkpoint.rig_parts.head.drive_file_id, "drive-head");
  assert.equal(Object.keys(result.checkpoint.rig_parts).length, REQUIRED_CHARACTER_RIG_PARTS.length);
});

test("manifest reconciliation refuses incomplete or hash-mismatched private Drive assets", () => {
  const project = { production: { character_assets: { [CHARACTER_ID]: { rig_parts: {} } } } };
  const manifest = {
    reference_sha256: "a".repeat(64),
    assets: REQUIRED_CHARACTER_RIG_PARTS.map((id) => ({ id, sha256: "b".repeat(64) }))
  };
  const result = reconcileCharacterAssetDriveCheckpoints(project, PROJECT_ID, CHARACTER_ID, manifest, []);
  assert.equal(result.referenceMissing, true);
  assert.equal(result.missingParts.length, REQUIRED_CHARACTER_RIG_PARTS.length);
});

test("private character asset storage rejects unauthenticated uploads", async () => {
  const response = await handleCharacterAssetUpload(await uploadRequest({ token: "" }), env());
  assert.equal(response.status, 401);
});

test("private character asset storage verifies project ownership", async () => {
  const response = await handleCharacterAssetUpload(await uploadRequest(), env(undefined, "987654321"));
  assert.equal(response.status, 403);
});

test("private Drive asset upload refuses any scene image before full QC approval", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    images: { qc: { status: "in_progress" } },
    production: {
      character_bible: BIBLE,
      scenes: [{ scene: 1, drive_file_id: "scene-drive-id", qc: { status: "pending" } }]
    }
  };
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "rig_part", name: REQUIRED_CHARACTER_RIG_PARTS[0] }),
    env(project)
  );
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "project_scene_images_not_fully_qc_approved_in_private_drive");
});

test("owned CPU rig parts can reuse checkpoints before scene image QC", async () => {
  const part = REQUIRED_CHARACTER_RIG_PARTS[0];
  const bytes = png();
  const digest = await sha(bytes);
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    images: { qc: { status: "in_progress" } },
    production: {
      character_bible: BIBLE,
      scenes: [{ scene: 1, drive_file_id: "scene-drive-id", qc: { status: "pending" } }],
      character_assets: {
        [CHARACTER_ID]: {
          status: "in_progress",
          reference: { drive_file_id: "drive-reference", sha256: "a".repeat(64) },
          rig_parts: { [part]: { drive_file_id: "drive-" + part, sha256: digest, asset_name: part } }
        }
      }
    }
  };
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "rig_part", name: part, bytes, generationMode: "owned_cpu_anatomy_engine" }),
    env(project)
  );
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.reused, true);
  assert.equal(result.drive_file_id, "drive-" + part);
});

test("canonical character reference checkpoint is reusable before scene images exist", async () => {
  const bytes = png(6);
  const digest = await sha(bytes);
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    images: { qc: { status: "not_started" } },
    production: {
      character_bible: BIBLE,
      scenes: [],
      character_assets: {
        [CHARACTER_ID]: {
          reference: { drive_file_id: "drive-reference-before-scenes", sha256: digest, asset_name: "character_reference" },
          rig_parts: {}
        }
      }
    }
  };
  const response = await handleCharacterAssetUpload(await uploadRequest({ bytes }), env(project));
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.reused, true);
  assert.equal(result.asset_type, "reference");
  assert.equal(result.drive_file_id, "drive-reference-before-scenes");
});

test("compact character reference preview can be checkpointed before scene images exist", async () => {
  const bytes = png(6);
  const digest = await sha(bytes);
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    images: { qc: { status: "not_started" } },
    production: {
      character_bible: BIBLE,
      scenes: [],
      character_assets: {
        [CHARACTER_ID]: {
          reference: { drive_file_id: "drive-reference-before-scenes", sha256: "b".repeat(64) },
          reference_preview: { drive_file_id: "drive-preview-before-scenes", sha256: digest, asset_name: "character_reference_preview" },
          rig_parts: {}
        }
      }
    }
  };
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "reference_preview", name: "character_reference_preview", bytes }),
    env(project)
  );
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.reused, true);
  assert.equal(result.asset_type, "reference_preview");
  assert.equal(result.drive_file_id, "drive-preview-before-scenes");
});

test("transparent rig parts remain blocked until scene image QC is complete", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    images: { qc: { status: "not_started" } },
    production: {
      character_bible: BIBLE,
      scenes: [],
      character_assets: { [CHARACTER_ID]: { reference: { drive_file_id: "drive-reference-before-scenes" }, rig_parts: {} } }
    }
  };
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "rig_part", name: REQUIRED_CHARACTER_RIG_PARTS[0] }),
    env(project)
  );
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "project_scene_images_not_fully_qc_approved_in_private_drive");
});

test("CPU procedural rig checkpoints are accepted before scene images and without vision QC", async () => {
  const referenceSha = "a".repeat(64);
  const partSha = "b".repeat(64);
  const manifest = {
    schema_version: 2,
    character_id: CHARACTER_ID,
    identity_lock: true,
    reference_image: "character_reference.png",
    reference_sha256: referenceSha,
    assets: REQUIRED_CHARACTER_RIG_PARTS.map((id) => ({
      id, filename: id + ".png", sha256: partSha
    })),
    rig: rigEntries(),
    ik_chains: ikChains(),
    rig_layout: {
      schema_version: 1, helper_anchor_count: 4,
      visual_qc_required: false, anatomy_qc_guaranteed: false
    },
    visual_qc: {
      status: "skipped", reason: "cpu_procedural_pack_no_vision_qc", automated: false
    },
    generation_policy: {
      provider_mode: "cpu_procedural", paid_services_allowed: false,
      automatic_paid_fallback: false
    }
  };
  const manifestBytes = new TextEncoder().encode(JSON.stringify(manifest));
  const manifestSha = await sha(manifestBytes);
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    images: { qc: { status: "not_started" } },
    production: {
      character_bible: BIBLE,
      character_asset_generation: { status: "queued", provider: "owned_cpu_anatomy_engine" },
      scenes: [],
      character_assets: {
        [CHARACTER_ID]: {
          status: "in_progress",
          reference: { drive_file_id: "drive-reference", sha256: referenceSha },
          rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((id) => [
            id, { drive_file_id: "drive-" + id, sha256: partSha, asset_name: id }
          ])),
          manifest: { drive_file_id: "drive-manifest", sha256: manifestSha, asset_name: "character_asset_manifest" }
        }
      }
    }
  };
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "manifest", name: "character_asset_manifest", bytes: manifestBytes, mime: "application/json" }),
    env(project)
  );
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.reused, true);
  assert.equal(result.asset_type, "manifest");
});

test("deferred visual QC permits structurally valid rig checkpoints for preview production", async () => {
  const bytes = png(6);
  const digest = await sha(bytes);
  const part = REQUIRED_CHARACTER_RIG_PARTS[0];
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    images: { qc: { status: "deferred", deferred_reason: "preview_first_production" } },
    production: {
      character_bible: BIBLE,
      scenes: [{ scene: 1, drive_file_id: "scene-drive-id", qc: { status: "deferred" } }],
      character_assets: { [CHARACTER_ID]: {
        reference: { drive_file_id: "drive-reference-id" },
        rig_parts: { [part]: { drive_file_id: "drive-" + part, sha256: digest, asset_name: part } }
      } }
    }
  };
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "rig_part", name: part, bytes }),
    env(project)
  );
  assert.equal(response.status, 200);
  assert.equal((await response.json()).reused, true);
});

test("rig parts require a PNG with an alpha channel", async () => {
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "rig_part", name: REQUIRED_CHARACTER_RIG_PARTS[0], bytes: png(2) }),
    env()
  );
  assert.equal(response.status, 400);
  assert.equal((await response.json()).error, "rig_part_requires_alpha_channel");
});

test("Colab queue token can securely reuse a project-owned character checkpoint", async () => {
  const bytes = png(6);
  const digest = await sha(bytes);
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: {
      character_bible: BIBLE,
      character_assets: {
        [CHARACTER_ID]: {
          reference: { drive_file_id: "drive-reference-id-123", sha256: digest, asset_name: "character_reference" },
          rig_parts: {}
        }
      }
    }
  };
  const workerEnv = env(project);
  workerEnv.COMFYUI_WORKER_TOKEN = "colab-worker-secret";
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ bytes, token: "colab-worker-secret" }), workerEnv
  );
  assert.equal(response.status, 200);
  assert.equal((await response.json()).reused, true);
});

test("a saved matching asset checkpoint is idempotently reused", async () => {
  const bytes = png(6);
  const digest = await sha(bytes);
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: {
      character_bible: BIBLE,
      character_assets: {
        [CHARACTER_ID]: {
          reference: { drive_file_id: "drive-reference-id-123", sha256: digest, asset_name: "character_reference" },
          rig_parts: {}
        }
      }
    }
  };
  const response = await handleCharacterAssetUpload(await uploadRequest({ bytes }), env(project));
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.reused, true);
  assert.equal(result.drive_file_id, "drive-reference-id-123");
});

test("manifest reference hash must match the canonical saved reference", async () => {
  const partHash = "a".repeat(64);
  const checkpoint = {
    reference: { drive_file_id: "drive-reference-id-123", sha256: "b".repeat(64) },
    rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((id) => [id, {
      drive_file_id: "drive-" + id + "-123", sha256: partHash
    }]))
  };
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: { character_bible: BIBLE, character_assets: { [CHARACTER_ID]: checkpoint } }
  };
  const manifest = {
    schema_version: 2,
    character_id: CHARACTER_ID, identity_lock: true,
    reference_sha256: "c".repeat(64),
    assets: REQUIRED_CHARACTER_RIG_PARTS.map((id) => ({ id, filename: id + ".png", sha256: partHash })),
    rig: rigEntries(),
    ik_chains: ikChains(),
    rig_layout: { schema_version: 1, visual_qc_required: false, helper_anchor_count: 4 },
    visual_qc: visualQc(),
    generation_policy: { paid_services_allowed: false, automatic_paid_fallback: false }
  };
  const bytes = new TextEncoder().encode(JSON.stringify(manifest));
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "manifest", name: "character_asset_manifest", bytes, mime: "application/json" }),
    env(project)
  );
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "manifest_reference_hash_does_not_match_saved_reference");
});

test("manifest cannot be committed before all sixteen rig parts are checkpointed", async () => {
  const manifest = {
    schema_version: 2,
    character_id: CHARACTER_ID,
    identity_lock: true,
    assets: REQUIRED_CHARACTER_RIG_PARTS.map((id) => ({ id, filename: id + ".png", sha256: "a".repeat(64) })),
    rig: rigEntries(),
    ik_chains: ikChains(),
    rig_layout: { schema_version: 1, visual_qc_required: false, helper_anchor_count: 4 },
    visual_qc: visualQc(),
    generation_policy: { paid_services_allowed: false, automatic_paid_fallback: false }
  };
  const bytes = new TextEncoder().encode(JSON.stringify(manifest));
  const response = await handleCharacterAssetUpload(
    await uploadRequest({ type: "manifest", name: "character_asset_manifest", bytes, mime: "application/json" }),
    env()
  );
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "cannot_commit_manifest_before_all_rig_parts");
});

test("daily free Neuron exhaustion is checkpointed without a paid fallback", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: { character_bible: BIBLE, character_assets: { [CHARACTER_ID]: { rig_parts: {} } } }
  };
  let persisted;
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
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
      project_id: PROJECT_ID, user_id: USER_ID, event: "quota_exhausted",
      quota: { limit_neurons_per_day: 10000, reset_policy: "00:00 UTC" }
    })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "paused_daily_neuron_limit");
  assert.equal(persisted.production.character_asset_generation.status, "paused_daily_neuron_limit");
  assert.equal(persisted.production.character_asset_generation.daily_limit_neurons, 10000);
  assert.equal(persisted.production.character_asset_generation.paid_fallback, false);
});

test("character asset stage events reject malformed user IDs before touching D1", async () => {
  const request = new Request("https://worker/internal/character-asset-event", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({ project_id: PROJECT_ID, user_id: "not-a-numeric-id", event: "quota_exhausted" })
  });
  const response = await handleCharacterAssetStageEvent(request, env());
  assert.equal(response.status, 400);
  assert.equal((await response.json()).error, "invalid_character_asset_stage_event");
});

test("ordinary character asset failures remain retryable and preserve checkpoints", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: { character_bible: BIBLE, character_assets: { [CHARACTER_ID]: {
      status: "in_progress", reference: { drive_file_id: "drive-reference-id-123" }, rig_parts: {}
    } } }
  };
  let persisted;
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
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
      error: "temporary network issue"
    })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "failed");
  assert.equal(persisted.production.character_asset_generation.retryable, true);
  assert.equal(persisted.production.character_asset_generation.paid_fallback, false);
  assert.equal(persisted.production.character_assets[CHARACTER_ID].reference.drive_file_id, "drive-reference-id-123");
});

test("pre-scene reference completion requires every canonical reference in private Drive", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: {
      character_bible: BIBLE,
      character_assets: {
        [CHARACTER_ID]: {
          reference: { drive_file_id: "drive-reference-id", sha256: "a".repeat(64) },
          reference_preview: { drive_file_id: "drive-reference-preview-id", sha256: "b".repeat(64) },
          rig_parts: {}
        }
      }
    }
  };
  let persisted;
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
    DB: {
      prepare(sql) {
        return { bind(...values) {
          if (sql.startsWith("SELECT")) return { first: async () => ({ user_id: USER_ID, project_json: JSON.stringify(project) }) };
          return { run: async () => { persisted = JSON.parse(values[1]); return { success: true }; } };
        } };
      }
    }
  };
  const request = new Request("https://worker/internal/character-asset-event", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({ project_id: PROJECT_ID, user_id: USER_ID, event: "references_completed" })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 200);
  assert.equal(persisted.production.character_references.status, "ready");
  assert.equal(persisted.production.character_references.character_count, 1);
  assert.equal(persisted.production.status, "character_references_ready");
});

test("pre-scene reference stage pauses at free Neuron quota without paid fallback", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: { character_bible: BIBLE }
  };
  let persisted;
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
    DB: { prepare(sql) { return { bind(...values) {
      if (sql.startsWith("SELECT")) return { first: async () => ({ user_id: USER_ID, project_json: JSON.stringify(project) }) };
      return { run: async () => { persisted = JSON.parse(values[1]); return { success: true }; } };
    } }; } }
  };
  const request = new Request("https://worker/internal/character-asset-event", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({
      project_id: PROJECT_ID, user_id: USER_ID, event: "references_quota_exhausted",
      provider: "Cloudflare Workers AI",
      quota: { limit_neurons_per_day: 10000, reset_policy: "daily UTC reset" }
    })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 200);
  assert.equal(persisted.production.character_references.status, "paused_daily_neuron_limit");
  assert.equal(persisted.production.character_references.paid_fallback, false);
});

test("pre-scene reference completion refuses to advance when a Drive reference is missing", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: { character_bible: BIBLE, character_assets: {} }
  };
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
    DB: { prepare(sql) { return { bind() { return { first: async () => ({ user_id: USER_ID, project_json: JSON.stringify(project) }) }; } }; } }
  };
  const request = new Request("https://worker/internal/character-asset-event", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({ project_id: PROJECT_ID, user_id: USER_ID, event: "references_completed" })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "canonical_character_references_not_all_checkpointed");
});

test("completed visual-QC event requires every character pack and marks generation ready", async () => {
  const completePack = {
    status: "ready",
    reference: { drive_file_id: "drive-reference-id-123" },
    rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((id) => [id, { drive_file_id: "drive-" + id }])),
    manifest: { drive_file_id: "drive-manifest-id" }
  };
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: { character_bible: BIBLE, character_assets: { [CHARACTER_ID]: completePack } }
  };
  let persisted;
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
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
    body: JSON.stringify({ project_id: PROJECT_ID, user_id: USER_ID, event: "completed" })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "ready");
  assert.equal(persisted.production.character_asset_generation.status, "ready");
  assert.equal(persisted.production.status, "character_assets_ready");
});

test("visual QC failure is checkpointed as manual review without automatic retry", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: { character_bible: BIBLE }
  };
  let persisted;
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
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
  const qcReport = {
    status: "manual_review", confidence: 0.62,
    supervisor: "independent_character_visual_qc",
    defects: ["left hand does not match the canonical reference"],
    correction_instructions: ["Regenerate left_hand with the canonical reference; preserve sleeve colour."]
  };
  const request = new Request("https://worker/internal/character-asset-event", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({
      project_id: PROJECT_ID, user_id: USER_ID, event: "qc_failed",
      qc_report: qcReport, error: "Independent visual QC requires manual review."
    })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "manual_review");
  assert.equal(persisted.production.character_asset_generation.status, "manual_review");
  assert.equal(persisted.production.character_asset_generation.retryable, false);
  assert.deepEqual(persisted.production.character_asset_generation.visual_qc_report, qcReport);
  assert.equal(persisted.production.status, "character_assets_manual_review");
});

test("private scene image download rejects missing authentication", async () => {
  const request = new Request(
    "https://worker/render-scene-image?project_id=" + PROJECT_ID +
    "&user_id=" + USER_ID + "&scene=1"
  );
  const response = await handleSceneImageDownload(request, env());
  assert.equal(response.status, 401);
  assert.equal((await response.json()).error, "unauthorized");
});

test("private scene image download requires project-wide and per-scene QC approval", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    images: { qc: { status: "passed" } },
    production: { scenes: [{ scene: 1, drive_file_id: "scene-drive-file-id", qc: { status: "pending" } }] }
  };
  const request = new Request(
    "https://worker/render-scene-image?project_id=" + PROJECT_ID +
    "&user_id=" + USER_ID + "&scene=1",
    { headers: { authorization: "Bearer " + TOKEN } }
  );
  const response = await handleSceneImageDownload(request, env(project));
  assert.equal(response.status, 404);
  assert.equal((await response.json()).error, "scene_image_not_qc_approved_in_private_drive");
});

test("private scene image download validates scene number before database access", async () => {
  let touched = false;
  const testEnv = { GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN, DB: { prepare() { touched = true; throw new Error("unexpected DB access"); } } };
  const request = new Request(
    "https://worker/render-scene-image?project_id=" + PROJECT_ID +
    "&user_id=" + USER_ID + "&scene=0",
    { headers: { authorization: "Bearer " + TOKEN } }
  );
  const response = await handleSceneImageDownload(request, testEnv);
  assert.equal(response.status, 400);
  assert.equal((await response.json()).error, "invalid_scene_asset_request");
  assert.equal(touched, false);
});

test("private asset download never serves a file absent from the project checkpoint", async () => {
  const request = new Request(
    "https://worker/render-character-asset?project_id=" + PROJECT_ID +
    "&user_id=" + USER_ID + "&character_id=" + CHARACTER_ID +
    "&asset_type=reference"
  , { headers: { authorization: "Bearer " + TOKEN } });
  const response = await handleCharacterAssetDownload(request, env());
  assert.equal(response.status, 404);
  assert.equal((await response.json()).error, "character_asset_not_checkpointed");
});

test("renderer cannot download a character asset until the complete pack is structurally checkpointed", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: {
      character_bible: BIBLE,
      character_assets: {
        [CHARACTER_ID]: {
          status: "in_progress",
          reference: { drive_file_id: "drive-reference-id" },
          rig_parts: {},
          manifest: null
        }
      }
    }
  };
  const request = new Request(
    "https://worker/render-character-asset?project_id=" + PROJECT_ID +
    "&user_id=" + USER_ID + "&character_id=" + CHARACTER_ID +
    "&asset_type=reference&purpose=render",
    { headers: { authorization: "Bearer " + TOKEN } }
  );
  const response = await handleCharacterAssetDownload(request, env(project));
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "character_asset_pack_not_structurally_ready_for_render");
});


test("renderer restores durable character checkpoints before enforcing the complete-pack gate", async () => {
  const project = {
    project_id: PROJECT_ID,
    owner_user_id: USER_ID,
    script: { status: "approved", script: "Approved test script." },
    production: { character_bible: BIBLE, character_assets: {} }
  };
  const savedAsset = {
    status: "ready",
    reference: { drive_file_id: "drive-reference", sha256: "a".repeat(64) },
    manifest: { drive_file_id: "drive-manifest", sha256: "b".repeat(64) },
    rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((part) => [
      part, { drive_file_id: "drive-" + part, sha256: "c".repeat(64) }
    ]))
  };
  const base = env(project);
  base.DB = {
    prepare(sql) {
      return {
        bind() {
          return {
            first: async () => ({ user_id: USER_ID, project_json: JSON.stringify(project) }),
            all: async () => ({ results: [{
              task_key: "character-" + CHARACTER_ID, status: "ready",
              checkpoint_json: JSON.stringify({ character_asset: savedAsset }),
              attempt: 1, updated_at: "2026-12-16T00:00:00.000Z"
            }] }),
            run: async () => ({ success: true })
          };
        }
      };
    }
  };
  const recovery = await restoreCharacterAssetCheckpoints(base, project);
  assert.equal(recovery.restored, 1);
  assert.equal(project.production.character_assets[CHARACTER_ID].status, "ready");
  const request = new Request(
    "https://worker/render-character-asset?project_id=" + PROJECT_ID +
    "&user_id=" + USER_ID + "&character_id=" + CHARACTER_ID +
    "&asset_type=reference_preview&purpose=render",
    { headers: { authorization: "Bearer " + TOKEN } }
  );
  const response = await handleCharacterAssetDownload(request, base);
  assert.equal(response.status, 404, JSON.stringify(await response.clone().json()));
  assert.equal((await response.json()).error, "character_asset_not_checkpointed");
});

test("workflow cleanup failure cannot overwrite an already recorded daily Neuron pause", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: {
      status: "character_assets_paused_daily_neuron_limit",
      character_bible: BIBLE,
      character_asset_generation: {
        status: "paused_daily_neuron_limit",
        provider: "Cloudflare Workers AI",
        daily_limit_neurons: 10000,
        paused_at: "2026-12-09T02:00:00.000Z",
        retry_after: "next provider daily reset",
        paid_fallback: false
      },
      character_assets: { [CHARACTER_ID]: { status: "in_progress", rig_parts: {} } }
    }
  };
  let persisted;
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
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
      error: "GitHub Actions cleanup ran after the quota handler"
    })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.status, "paused_daily_neuron_limit");
  assert.equal(result.retry_after, "next provider daily reset");
  assert.equal(persisted.production.character_asset_generation.status, "paused_daily_neuron_limit");
  assert.equal(persisted.production.character_asset_generation.daily_limit_neurons, 10000);
  assert.equal(persisted.production.character_asset_generation.paid_fallback, false);
  assert.equal(persisted.production.status, "character_assets_paused_daily_neuron_limit");
});


test("QC-only pass promotes only the reviewed existing rig after strict report validation", async () => {
  const project = {
    owner_user_id: USER_ID,
    script: { status: "approved" },
    production: {
      character_bible: BIBLE,
      character_asset_generation: { status: "manual_review" },
      character_assets: {
        [CHARACTER_ID]: {
          status: "manual_review",
          reference: { drive_file_id: "drive-reference" },
          rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((id) => [id, { drive_file_id: "drive-" + id }])),
          manifest: { drive_file_id: "drive-manifest" }
        }
      }
    }
  };
  let persisted;
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET,
    RENDER_RUNNER_TOKEN: TOKEN,
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            if (sql.startsWith("SELECT")) return { first: async () => ({ user_id: USER_ID, project_json: JSON.stringify(project) }) };
            return { run: async () => { persisted = JSON.parse(values[1]); return { success: true }; } };
          }
        };
      }
    }
  };
  const qcReport = {
    qc_only: true, status: "passed", character_id: CHARACTER_ID, confidence: 0.96,
    model: "local_qwen2_5_vl_3b", supervisor: "independent_character_visual_qc",
    structural_preflight: { status: "passed" },
    checks: {
      identity_match: "pass", face_hair_consistency: "pass",
      outfit_palette_consistency: "pass", anatomy_and_proportions: "pass",
      joint_alignment: "pass", all_parts_present: "pass"
    },
    defects: [], correction_instructions: []
  };
  const request = new Request("https://worker/internal/character-asset-event", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({
      project_id: PROJECT_ID, user_id: USER_ID, event: "qc_passed",
      character_id: CHARACTER_ID, qc_report: qcReport
    })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "ready");
  assert.equal(persisted.production.character_assets[CHARACTER_ID].status, "ready");
  assert.deepEqual(persisted.production.character_assets[CHARACTER_ID].visual_qc_report, qcReport);
  assert.equal(persisted.production.character_asset_generation.status, "ready");
  assert.equal(persisted.production.status, "character_assets_ready");
});

test("QC-only pass event rejects a report with a failed visual check", async () => {
  const project = {
    owner_user_id: USER_ID, script: { status: "approved" },
    production: {
      character_bible: BIBLE,
      character_assets: { [CHARACTER_ID]: { status: "manual_review" } }
    }
  };
  const eventEnv = {
    GOOGLE_OAUTH_CLIENT_SECRET: TEST_OAUTH_SECRET, RENDER_RUNNER_TOKEN: TOKEN,
    DB: { prepare(sql) { return { bind() { return { first: async () => ({ user_id: USER_ID, project_json: JSON.stringify(project) }) }; } }; } }
  };
  const qcReport = {
    qc_only: true, status: "passed", character_id: CHARACTER_ID, confidence: 0.96,
    supervisor: "independent_character_visual_qc",
    checks: { identity_match: "fail" }, defects: [], correction_instructions: []
  };
  const request = new Request("https://worker/internal/character-asset-event", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({
      project_id: PROJECT_ID, user_id: USER_ID, event: "qc_passed",
      character_id: CHARACTER_ID, qc_report: qcReport
    })
  });
  const response = await handleCharacterAssetStageEvent(request, eventEnv);
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "invalid_existing_rig_qc_pass_report");
});


test("character asset checkpoints restore packs and generation state for the exact script version", async () => {
  const project = {
    project_id: PROJECT_ID,
    files: { "scripts/narration.txt": "Approved script version A" },
    production: { character_bible: { characters: [{ id: CHARACTER_ID }] }, character_assets: {} }
  };
  const savedAsset = {
    status: "ready", updated_at: "2026-12-12T12:00:00.000Z",
    reference: { drive_file_id: "reference-drive-id", sha256: "a".repeat(64) },
    rig_parts: { head: { drive_file_id: "head-drive-id", sha256: "b".repeat(64) } },
    manifest: { drive_file_id: "manifest-drive-id", sha256: "c".repeat(64) }
  };
  const savedGeneration = { status: "ready", character_count: 1, completed_characters: 1, updated_at: "2026-12-12T12:00:00.000Z" };
  const rows = [
    { task_key: "character-" + CHARACTER_ID, status: "ready", checkpoint_json: JSON.stringify({ character_asset: savedAsset }), attempt: 0, updated_at: savedAsset.updated_at },
    { task_key: "generation-state", status: "ready", checkpoint_json: JSON.stringify({ generation: savedGeneration }), attempt: 0, updated_at: savedGeneration.updated_at }
  ];
  const DB = { prepare() { return { bind() { return { all: async () => ({ results: rows }) }; } }; } };
  const result = await restoreCharacterAssetCheckpoints({ DB }, project);
  assert.equal(result.restored, 2);
  assert.deepEqual(project.production.character_assets[CHARACTER_ID], savedAsset);
  assert.equal(project.production.character_asset_generation.status, "ready");
  assert.equal(project.production.status, "character_assets_ready");
});

test("character asset checkpoint restore does not replace a newer aggregate asset", async () => {
  const newer = { status: "ready", updated_at: "2026-12-13T12:00:00.000Z", reference: { drive_file_id: "newer" } };
  const project = {
    project_id: PROJECT_ID,
    files: { "scripts/narration.txt": "Approved script version B" },
    production: { character_bible: { characters: [{ id: CHARACTER_ID }] }, character_assets: { [CHARACTER_ID]: newer } }
  };
  const DB = { prepare() { return { bind() { return { all: async () => ({ results: [
    { task_key: "character-" + CHARACTER_ID, status: "ready",
      checkpoint_json: JSON.stringify({ character_asset: { status: "ready", updated_at: "2026-12-12T12:00:00.000Z", reference: { drive_file_id: "older" } } }),
      attempt: 0, updated_at: "2026-12-12T12:00:00.000Z" }
  ] }) }; } }; } };
  const result = await restoreCharacterAssetCheckpoints({ DB }, project);
  assert.equal(result.restored, 0);
  assert.equal(project.production.character_assets[CHARACTER_ID].reference.drive_file_id, "newer");
});

test("character asset checkpoint persistence hashes the saved narration file", async () => {
  let saved;
  const DB = { prepare() { return { bind(...args) { saved = args; return { run: async () => ({ success: true }) }; } }; } };
  const project = { project_id: PROJECT_ID, files: { "scripts/narration.txt": "Narration from saved project file" } };
  const ok = await persistCharacterAssetCheckpoint({ DB }, project, CHARACTER_ID, "ready", { character_asset: { status: "ready" } });
  assert.equal(ok, true);
  assert.equal(saved[1], await (async () => {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("Narration from saved project file"));
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  })());
});
