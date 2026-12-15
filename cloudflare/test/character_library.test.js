import test from "node:test";
import assert from "node:assert/strict";
import { handleCharacterLibraryResolve } from "../src/character_library.js";
import { REQUIRED_CHARACTER_RIG_PARTS } from "../src/character_asset_storage.js";

const USER_ID = "123456789", CURRENT_ID = "project_current_123456789", SOURCE_ID = "project_source_123456789";
const TOKEN = [...new Uint8Array(await crypto.subtle.digest("SHA-256",
  new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:test-private-oauth-secret")))]
  .map((b) => b.toString(16).padStart(2, "0")).join("");
const character = {
  id: "rutuja", name: "Rutuja", face_and_hair: "oval face, long black hair",
  body_and_posture: "slim build, upright posture", fixed_costume: "cream kurta",
  distinctive_details: "small silver hair clip"
};
const digest = "a".repeat(64);
const record = (name) => ({ drive_file_id: "drive-file-" + name, sha256: digest });
function makeProject(id, char, packs = {}) {
  return {
    project_id: id, owner_user_id: USER_ID, script: { status: "approved" },
    production: { character_bible: { visual_style: "premium 2D anime", characters: [char] }, character_assets: packs }
  };
}
function makeEnv(current, source, owner = USER_ID, simulateConcurrentUpdate = false) {
  let saved = "";
  let currentProject = structuredClone(current);
  let updateCalls = 0;
  const driveFiles = [];
  for (const [characterId, pack] of Object.entries(source.production.character_assets || {})) {
    const add = (record, assetType, assetName) => {
      if (!record?.drive_file_id) return;
      driveFiles.push({ id: record.drive_file_id, appProperties: {
        untraced_project_id: SOURCE_ID, untraced_character_id: characterId,
        untraced_asset_type: assetType, untraced_asset_name: assetName,
        untraced_sha256: record.sha256
      }});
    };
    add(pack.reference, "reference", "character_reference");
    add(pack.manifest, "manifest", "character_asset_manifest");
    for (const [part, record] of Object.entries(pack.rig_parts || {})) add(record, "rig_part", part);
  }
  return {
    __TEST_DRIVE_ASSET_INVENTORY: driveFiles,
    GOOGLE_OAUTH_CLIENT_SECRET: "test-private-oauth-secret",
    DB: {
      prepare(sql) {
        return { bind(...args) {
          if (sql.startsWith("SELECT user_id, status")) return {
            first: async () => ({ user_id: owner, status: "approved", project_json: JSON.stringify(currentProject) })
          };
          if (sql.startsWith("SELECT project_id, json_extract")) return {
            all: async () => ({ results: [{
              project_id: SOURCE_ID, owner_user_id: USER_ID,
              character_bible: JSON.stringify(source.production.character_bible),
              character_assets: JSON.stringify(source.production.character_assets)
            }] })
          };
          if (sql.startsWith("UPDATE projects")) return { run: async () => {
            updateCalls++;
            if (simulateConcurrentUpdate && updateCalls === 1) {
              currentProject.production.concurrent_status_marker = "preserve-me";
              return { meta: { changes: 0 } };
            }
            saved = args[1];
            currentProject = JSON.parse(args[1]);
            return { meta: { changes: 1 } };
          } };
          throw new Error("Unexpected SQL: " + sql);
        } };
      },
      getSaved: () => saved
    }
  };
}
function req(token = TOKEN) {
  return new Request("https://worker/internal/character-library/resolve", {
    method: "POST",
    headers: { authorization: token ? "Bearer " + token : "", "content-type": "application/json" },
    body: JSON.stringify({ project_id: CURRENT_ID, user_id: USER_ID })
  });
}
test("reuses a complete same-owner rig across projects with matching locked identity", async () => {
  const pack = {
    status: "ready", reference: record("reference"), reference_preview: record("preview"),
    rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((part) => [part, record(part)])),
    manifest: record("manifest")
  };
  const env = makeEnv(makeProject(CURRENT_ID, character), makeProject(SOURCE_ID, character, { rutuja: pack }));
  const response = await handleCharacterLibraryResolve(req(), env);
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.reused_characters, 1);
  assert.equal(result.reused_complete_rigs, 1);
  assert.equal(result.character_assets.rutuja.status, "ready");
  assert.equal(result.character_assets.rutuja.reused_from_project_id, SOURCE_ID);
  assert.ok(env.DB.getSaved());
});
test("merges character library results after a concurrent project status update", async () => {
  const pack = {
    status: "ready", reference: record("reference"), manifest: record("manifest"),
    rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((part) => [part, record(part)]))
  };
  const env = makeEnv(
    makeProject(CURRENT_ID, character),
    makeProject(SOURCE_ID, character, { rutuja: pack }),
    USER_ID,
    true
  );
  const response = await handleCharacterLibraryResolve(req(), env);
  assert.equal(response.status, 200);
  const saved = JSON.parse(env.DB.getSaved());
  assert.equal(saved.production.concurrent_status_marker, "preserve-me");
  assert.equal(saved.production.character_assets.rutuja.status, "ready");
  assert.equal(saved.production.character_library.status, "checked");
});

test("replaces a story character with a role-compatible complete private rig", async () => {
  const target = {
    ...character, id: "aryaman", name: "Aryaman", role: "Gurukul student",
    age_range: "young adult", face_and_hair: "round face, short brown hair",
    body_and_posture: "athletic build", fixed_costume: "blue tunic",
    distinctive_details: "red scarf"
  };
  const source = {
    ...character, id: "old_student", name: "Old Student", role: "student",
    age_range: "young adult", face_and_hair: "oval face, long black hair",
    body_and_posture: "slim build, upright posture", fixed_costume: "cream kurta",
    distinctive_details: "small silver hair clip"
  };
  const pack = {
    status: "ready", reference: record("reference"), manifest: record("manifest"),
    rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((part) => [part, record(part)]))
  };
  const env = makeEnv(makeProject(CURRENT_ID, target), makeProject(SOURCE_ID, source, { old_student: pack }));
  const response = await handleCharacterLibraryResolve(req(), env);
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.reused_complete_rigs, 1);
  assert.equal(result.character_assets.aryaman.status, "ready");
  assert.equal(result.character_assets.aryaman.reuse_match, "compatible_complete_rig");
  assert.equal(result.character_assets.aryaman.reused_from_character_id, "old_student");
  const saved = JSON.parse(env.DB.getSaved());
  assert.equal(saved.production.character_bible.characters[0].name, "Aryaman");
  assert.equal(saved.production.character_bible.characters[0].face_and_hair, source.face_and_hair);
  assert.equal(saved.production.character_bible.characters[0].asset_character_replaced, true);
});

test("does not substitute a complete rig with an incompatible story role", async () => {
  const target = { ...character, id: "aryaman", role: "Gurukul student", age_range: "young adult" };
  const source = { ...character, id: "old_guard", role: "soldier guard", age_range: "young adult", face_and_hair: "square face, shaved head", fixed_costume: "leather armor", distinctive_details: "iron helmet" };
  const pack = {
    status: "ready", reference: record("reference"), manifest: record("manifest"),
    rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((part) => [part, record(part)]))
  };
  const response = await handleCharacterLibraryResolve(
    req(), makeEnv(makeProject(CURRENT_ID, target), makeProject(SOURCE_ID, source, { old_guard: pack }))
  );
  assert.equal(response.status, 200);
  assert.equal((await response.json()).reused_characters, 0);
});

test("does not match by character name when identity anchors are missing", async () => {
  const current = makeProject(CURRENT_ID, { id: "rutuja", name: "Rutuja" });
  const sourcePack = {
    status: "ready", reference: record("reference"), manifest: record("manifest"),
    rig_parts: Object.fromEntries(REQUIRED_CHARACTER_RIG_PARTS.map((part) => [part, record(part)]))
  };
  const response = await handleCharacterLibraryResolve(req(), makeEnv(current, makeProject(SOURCE_ID, character, { rutuja: sourcePack })));
  assert.equal(response.status, 200);
  assert.equal((await response.json()).reused_characters, 0);
});
test("rejects unauthenticated library lookups", async () => {
  const response = await handleCharacterLibraryResolve(req(""), makeEnv(makeProject(CURRENT_ID, character), makeProject(SOURCE_ID, character)));
  assert.equal(response.status, 401);
});
test("rejects a project owned by another user", async () => {
  const response = await handleCharacterLibraryResolve(req(), makeEnv(makeProject(CURRENT_ID, character), makeProject(SOURCE_ID, character), "987654321"));
  assert.equal(response.status, 403);
});
