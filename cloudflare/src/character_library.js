import { deriveRenderUploadToken, listPrivateDriveCharacterAssetInventory } from "./youtube_publishing.js";
import { REQUIRED_CHARACTER_RIG_PARTS } from "./character_asset_storage.js";
const noStore = { "cache-control": "no-store" };

async function authorized(request, env) {
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!supplied) return false;
  const expectedRender = await deriveRenderUploadToken(env);
  const expectedComfyui = String(env.COMFYUI_WORKER_TOKEN || "");
  return Boolean((expectedRender && supplied.length === expectedRender.length && supplied === expectedRender)
    || (expectedComfyui && supplied.length === expectedComfyui.length && supplied === expectedComfyui));
}
function norm(value) { return String(value || "").normalize("NFKC").trim().replace(/\s+/g, " ").toLowerCase(); }
async function fingerprint(character, bible) {
  const fields = [
    norm(character.face_and_hair || character.face), norm(character.body_and_posture),
    norm(character.fixed_costume || character.outfit),
    norm(character.distinctive_details || character.identity_anchors),
    norm(character.palette || bible.visual_style)
  ];
  if (fields.slice(0, 4).some((value) => !value)) return "";
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(fields)));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function validRecord(record) { return Boolean(record?.drive_file_id && /^[a-f0-9]{64}$/i.test(String(record.sha256 || ""))); }
function roleClass(character) {
  const value = norm([character?.role, character?.story_role, character?.archetype].filter(Boolean).join(" "));
  const groups = [
    ["student", ["student", "pupil", "learner", "shishya", "vidyarthi", "विद्यार्थी", "शिष्य"]],
    ["mentor", ["guru", "gurudev", "mentor", "teacher", "acharya", "आचार्य", "गुरु", "शिक्षक"]],
    ["royal", ["king", "queen", "prince", "princess", "राजा", "राणी", "राजकुमार"]],
    ["guard", ["guard", "soldier", "warrior", "sentry", "रक्षक", "सैनिक", "योद्धा"]],
    ["merchant", ["merchant", "trader", "shopkeeper", "व्यापारी"]],
    ["child", ["child", "kid", "बालक", "मूल"]],
    ["elder", ["elder", "old man", "old woman", "वृद्ध", "वयोवृद्ध"]]
  ];
  for (const [group, words] of groups) if (words.some((word) => value.includes(norm(word)))) return group;
  return "";
}
function ageClass(character) {
  const value = norm(character?.age_range || character?.age || character?.life_stage);
  if (!value) return "";
  if (/child|kid|बाल|मूल/.test(value)) return "child";
  if (/teen|adolescent|किशोर/.test(value)) return "teen";
  if (/elder|old|senior|वृद्ध/.test(value)) return "elder";
  if (/young|adult|प्रौढ|तरुण/.test(value)) return "adult";
  const years = value.match(/\d{1,3}/);
  if (years) { const n = Number(years[0]); return n < 13 ? "child" : n < 20 ? "teen" : n >= 60 ? "elder" : "adult"; }
  return "";
}
function compatibleCharacter(target, source) {
  const targetRole = roleClass(target), sourceRole = roleClass(source);
  if (!targetRole || targetRole !== sourceRole) return false;
  const targetAge = ageClass(target), sourceAge = ageClass(source);
  if (targetAge && sourceAge && targetAge !== sourceAge) return false;
  const targetGender = norm(target?.gender || target?.sex);
  const sourceGender = norm(source?.gender || source?.sex);
  if (targetGender && sourceGender && targetGender !== sourceGender) return false;
  return true;
}

function completeRig(pack) {
  return pack?.status === "ready" && validRecord(pack.reference) && validRecord(pack.manifest)
    && REQUIRED_CHARACTER_RIG_PARTS.every((part) => validRecord(pack.rig_parts?.[part]));
}

export async function handleCharacterLibraryResolve(request, env) {
  if (!await authorized(request, env)) return Response.json({ error: "unauthorized" }, { status: 401, headers: noStore });
  if (request.method !== "POST") return Response.json({ error: "method_not_allowed" }, { status: 405, headers: noStore });
  if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503, headers: noStore });
  try {
    const body = await request.json();
    const projectId = String(body?.project_id || ""), userId = String(body?.user_id || "");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\d{0,19}$/.test(userId)) {
      return Response.json({ error: "invalid_character_library_request" }, { status: 400, headers: noStore });
    }
    const currentRow = await env.DB.prepare("SELECT user_id, status, updated_at, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
    if (!currentRow || String(currentRow.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403, headers: noStore });
    const project = JSON.parse(currentRow.project_json || "{}");
    if (String(project.owner_user_id || "") !== userId || project.script?.status !== "approved") {
      return Response.json({ error: "project_not_owned_or_script_not_approved" }, { status: 403, headers: noStore });
    }
    const bible = project.production?.character_bible || {};
    const characters = Array.isArray(bible.characters) ? bible.characters : [];
    if (!characters.length) return Response.json({ error: "character_bible_missing" }, { status: 409, headers: noStore });

    // Fetch only the small Character Bible and asset-checkpoint JSON columns, not
    // complete historical project manifests and their scene lists.
    const rows = { results: [] };
    let offset = 0;
    while (true) {
      const page = await env.DB.prepare(
        "SELECT project_id, json_extract(project_json, '$.owner_user_id') AS owner_user_id, " +
        "json_extract(project_json, '$.production.character_bible') AS character_bible, " +
        "json_extract(project_json, '$.production.character_assets') AS character_assets " +
        "FROM projects WHERE user_id = ? AND project_id != ? " +
        "AND json_extract(project_json, '$.production.character_assets') IS NOT NULL " +
        "ORDER BY updated_at DESC LIMIT 500 OFFSET " + offset
      ).bind(userId, projectId).all();
      const pageRows = page.results || [];
      rows.results.push(...pageRows);
      if (pageRows.length < 500) break;
      offset += 500;
      if (offset >= 50000) throw new Error("Character Library history exceeds the safe 50,000-project scan limit; refusing a partial match.");
    }

    // D1 identifies candidate project/character packs. A full private Drive
    // inventory verifies that every referenced file still exists for this owner.
    const driveFiles = Array.isArray(env.__TEST_DRIVE_ASSET_INVENTORY)
      ? env.__TEST_DRIVE_ASSET_INVENTORY
      : await listPrivateDriveCharacterAssetInventory(env, userId);
    const driveById = new Map(driveFiles.map((file) => [String(file.id), file]));
    const driveRecordMatches = (record, sourceProjectId, sourceId, assetType, assetName) => {
      if (!validRecord(record)) return false;
      const file = driveById.get(String(record.drive_file_id));
      const props = file?.appProperties || {};
      return Boolean(file && String(props.untraced_project_id || "") === sourceProjectId
        && String(props.untraced_character_id || "") === sourceId
        && String(props.untraced_asset_type || "") === assetType
        && String(props.untraced_asset_name || "") === assetName
        && String(props.untraced_sha256 || "").toLowerCase() === String(record.sha256 || "").toLowerCase());
    };
    const driveCompleteRig = (pack, sourceProjectId, sourceId) =>
      pack?.status === "ready"
      && driveRecordMatches(pack.reference, sourceProjectId, sourceId, "reference", "character_reference")
      && driveRecordMatches(pack.manifest, sourceProjectId, sourceId, "manifest", "character_asset_manifest")
      && REQUIRED_CHARACTER_RIG_PARTS.every((part) =>
        driveRecordMatches(pack.rig_parts?.[part], sourceProjectId, sourceId, "rig_part", part));
    const assets = { ...(project.production?.character_assets || {}) };
    let reusedCharacters = 0, reusedCompleteRigs = 0, reusedReferences = 0;
    for (const target of characters) {
      const targetId = String(target.character_id || target.id || "");
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(targetId)) continue;
      const targetKey = await fingerprint(target, bible);
      if (!targetKey) continue;
      const current = assets[targetId] || {};
      if (driveCompleteRig(current, projectId, targetId)) continue;
      let best = null, bestScore = -1;
      for (const row of rows.results || []) {
        if (String(row.owner_user_id || "") !== userId) continue;
        let sourceBible, sourceAssets;
        try {
          sourceBible = typeof row.character_bible === "string" ? JSON.parse(row.character_bible) : row.character_bible;
          sourceAssets = typeof row.character_assets === "string" ? JSON.parse(row.character_assets) : row.character_assets;
        } catch { continue; }
        if (!sourceBible || !sourceAssets) continue;
        for (const sourceCharacter of (Array.isArray(sourceBible.characters) ? sourceBible.characters : [])) {
          const exactIdentity = Boolean(targetKey) && await fingerprint(sourceCharacter, sourceBible) === targetKey;
          if (!exactIdentity && !compatibleCharacter(target, sourceCharacter)) continue;
          const sourceId = String(sourceCharacter.character_id || sourceCharacter.id || "");
          const pack = sourceAssets[sourceId];
          if (!pack || !driveRecordMatches(pack.reference, String(row.project_id), sourceId, "reference", "character_reference")) continue;
          const count = REQUIRED_CHARACTER_RIG_PARTS.filter((part) =>
            driveRecordMatches(pack.rig_parts?.[part], String(row.project_id), sourceId, "rig_part", part)).length;
          const manifestPresent = driveRecordMatches(pack.manifest, String(row.project_id), sourceId, "manifest", "character_asset_manifest");
          const fullRig = count === REQUIRED_CHARACTER_RIG_PARTS.length && manifestPresent
            && driveCompleteRig(pack, String(row.project_id), sourceId);
          if (!exactIdentity && !fullRig) continue;
          const score = (exactIdentity ? 1000 : 100) + count + (manifestPresent ? 1 : 0);
          if (score > bestScore) {
            bestScore = score;
            best = { sourceProjectId: String(row.project_id), sourceId, pack, sourceCharacter, exactIdentity };
          }
        }
      }
      if (!best) continue;
      const sourcePack = best.pack;
      const canSkip = driveCompleteRig(sourcePack, best.sourceProjectId, best.sourceId);
      const merged = canSkip ? { ...sourcePack } : {
        ...sourcePack, ...current, reference: sourcePack.reference,
        reference_preview: sourcePack.reference_preview || current.reference_preview || null,
        rig_parts: { ...(sourcePack.rig_parts || {}), ...(current.rig_parts || {}) },
        manifest: sourcePack.manifest || current.manifest || null
      };
      merged.reused_from_project_id = best.sourceProjectId;
      merged.reused_from_character_id = best.sourceId;
      merged.identity_fingerprint = targetKey;
      merged.reuse_match = best.exactIdentity ? "exact_identity" : "compatible_complete_rig";
      if (!best.exactIdentity) {
        for (const key of ["face_and_hair", "face", "hair", "body_and_posture", "fixed_costume",
          "outfit", "distinctive_details", "identity_anchors", "palette", "visual_design_instruction"]) {
          if (best.sourceCharacter?.[key] != null) target[key] = best.sourceCharacter[key];
        }
        target.asset_character_replaced = true;
        target.asset_source_project_id = best.sourceProjectId;
        target.asset_source_character_id = best.sourceId;
      }
      merged.reused_at = new Date().toISOString();
      merged.status = canSkip ? "ready" : "in_progress";
      merged.reused_rig_parts = REQUIRED_CHARACTER_RIG_PARTS.filter((part) => validRecord(merged.rig_parts?.[part])).length;
      assets[targetId] = merged;
      reusedCharacters++; reusedReferences++;
      if (canSkip) reusedCompleteRigs++;
    }
    project.production = { ...(project.production || {}), character_bible: bible, character_assets: assets };
    project.production.character_library = {
      status: "checked", reused_characters: reusedCharacters,
      reused_references: reusedReferences, reused_complete_rigs: reusedCompleteRigs,
      checked_at: new Date().toISOString(), scope: "same_owner_private_drive_only"
    };
    const updatedAt = new Date().toISOString();
    let saved = await env.DB.prepare("UPDATE projects SET updated_at = ?, project_json = ? WHERE project_id = ? AND project_json = ?")
      .bind(updatedAt, JSON.stringify(project), projectId, currentRow.project_json).run();
    if (!Number(saved?.meta?.changes || 0)) {
      // The Drive inventory scan can take long enough for the production status
      // webhook to update the same project. Re-read once and merge only the
      // character-library fields, preserving all concurrent scene/status changes.
      const latestRow = await env.DB.prepare(
        "SELECT user_id, status, updated_at, project_json FROM projects WHERE project_id = ?"
      ).bind(projectId).first();
      if (!latestRow || String(latestRow.user_id) !== userId) {
        return Response.json({ error: "project_changed_during_character_library_lookup" }, { status: 409, headers: noStore });
      }
      const latestProject = JSON.parse(latestRow.project_json || "{}");
      const latestBible = latestProject.production?.character_bible || {};
      const latestCharacters = Array.isArray(latestBible.characters) ? latestBible.characters : [];
      const sameCharacterSet = latestCharacters.length === characters.length
        && characters.every((target) => latestCharacters.some((candidate) =>
          String(candidate.character_id || candidate.id || "") === String(target.character_id || target.id || "")));
      const sameScript = latestProject.script?.status === "approved"
        && String(latestProject.owner_user_id || "") === userId;
      if (!sameCharacterSet || !sameScript) {
        return Response.json({ error: "project_changed_during_character_library_lookup" }, { status: 409, headers: noStore });
      }
      const latestAssets = { ...(latestProject.production?.character_assets || {}) };
      for (const [characterId, resolvedPack] of Object.entries(assets)) {
        const latestPack = latestAssets[characterId] || {};
        latestAssets[characterId] = {
          ...resolvedPack,
          ...latestPack,
          reference: latestPack.reference || resolvedPack.reference,
          reference_preview: latestPack.reference_preview || resolvedPack.reference_preview || null,
          rig_parts: { ...(resolvedPack.rig_parts || {}), ...(latestPack.rig_parts || {}) },
          manifest: latestPack.manifest || resolvedPack.manifest || null,
          status: latestPack.status === "ready" ? "ready" : resolvedPack.status
        };
      }
      latestProject.production = {
        ...(latestProject.production || {}),
        character_bible: bible,
        character_assets: latestAssets,
        character_library: project.production.character_library
      };
      const retryAt = new Date().toISOString();
      saved = await env.DB.prepare("UPDATE projects SET updated_at = ?, project_json = ? WHERE project_id = ? AND project_json = ?")
        .bind(retryAt, JSON.stringify(latestProject), projectId, latestRow.project_json).run();
      if (!Number(saved?.meta?.changes || 0)) {
        return Response.json({ error: "project_changed_during_character_library_lookup" }, { status: 409, headers: noStore });
      }
      Object.assign(assets, latestAssets);
    }
    return Response.json({
      ok: true, project_id: projectId, character_assets: assets,
      reused_characters: reusedCharacters, reused_references: reusedReferences,
      reused_complete_rigs: reusedCompleteRigs,
      generation_policy: "generate_missing_assets_only", paid_fallback: false
    }, { headers: noStore });
  } catch (error) {
    console.error("Character library resolution failed", String(error?.message || error).slice(0, 300));
    return Response.json({ error: String(error?.message || error).slice(0, 300) }, { status: 500, headers: noStore });
  }
}
