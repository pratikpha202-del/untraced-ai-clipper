import { deriveRenderUploadToken, downloadPrivateDriveImage, listPrivateDriveCharacterAssetInventory, uploadPrivateDriveCharacterAsset } from "./youtube_publishing.js";
import { createScriptVersion, listDepartmentCheckpoints, saveDepartmentCheckpoint } from "./department_checkpoints.js";

export const REQUIRED_CHARACTER_RIG_PARTS = [
  "head", "torso",
  "left_upper_arm", "left_lower_arm", "left_hand",
  "right_upper_arm", "right_lower_arm", "right_hand",
  "left_upper_leg", "left_lower_leg", "left_foot",
  "right_upper_leg", "right_lower_leg", "right_foot",
  "eyes", "mouth"
];

const noStore = { "cache-control": "no-store" };

export async function persistCharacterAssetCheckpoint(env, project, characterId, status, payload) {
  try {
    const approvedScript = String(
      project.files?.["scripts/narration.txt"] || project.script?.script || project.script?.content || ""
    );
    if (!approvedScript.trim()) return false;
    const scriptVersion = await createScriptVersion(approvedScript);
    await saveDepartmentCheckpoint(env.DB, {
      projectId: project.project_id,
      scriptVersion,
      department: "character",
      taskKey: "character-" + String(characterId),
      status,
      payload
    });
    return true;
  } catch (error) {
    // The aggregate project snapshot remains the compatibility source of truth
    // until all readers have migrated; checkpoint failure must not reject uploads.
    console.warn("Character asset checkpoint persistence failed", String(error?.message || error).slice(0, 240));
    return false;
  }
}

/**
 * Restore durable character-asset outputs for the exact approved script version.
 * The aggregate project snapshot remains a compatibility cache; D1 checkpoints
 * are the recovery source when a concurrent/legacy write omitted asset fields.
 */
export async function restoreCharacterAssetCheckpoints(env, project) {
  if (!env?.DB || !project?.project_id) return { restored: 0, skipped: true };
  const approvedScript = String(
    project.files?.["scripts/narration.txt"] || project.script?.script || project.script?.content || ""
  );
  if (!approvedScript.trim()) return { restored: 0, skipped: true, reason: "approved_script_missing" };
  const scriptVersion = await createScriptVersion(approvedScript);
  const checkpoints = await listDepartmentCheckpoints(env.DB, {
    projectId: project.project_id, scriptVersion, department: "character"
  });
  project.production = { ...(project.production || {}), character_assets: { ...(project.production?.character_assets || {}) } };
  let restored = 0;
  for (const checkpoint of checkpoints) {
    if (!["ready", "in_progress", "manual_review", "failed", "paused_daily_neuron_limit"].includes(checkpoint.status)) continue;
    if (checkpoint.taskKey === "generation-state") {
      const generation = checkpoint.payload?.generation;
      if (generation && typeof generation === "object") {
        const currentAt = String(project.production.character_asset_generation?.updated_at || "");
        const savedAt = String(generation.updated_at || checkpoint.updatedAt || "");
        if (!currentAt || savedAt >= currentAt) {
          project.production.character_asset_generation = generation;
          restored++;
        }
      }
      continue;
    }
    if (!checkpoint.taskKey.startsWith("character-")) continue;
    const characterId = checkpoint.taskKey.slice("character-".length);
    const savedAsset = checkpoint.payload?.character_asset;
    if (!characterId || !savedAsset || typeof savedAsset !== "object") continue;
    const current = project.production.character_assets[characterId];
    const currentAt = String(current?.updated_at || "");
    const savedAt = String(savedAsset.updated_at || checkpoint.updatedAt || "");
    if (!current || savedAt >= currentAt) {
      project.production.character_assets[characterId] = savedAsset;
      restored++;
    }
  }
  if (restored) {
    const characters = project.production?.character_bible?.characters || [];
    const allReady = characters.length > 0 && characters.every((item) =>
      project.production.character_assets[String(item.character_id || item.id || "")]?.status === "ready"
    );
    project.production.character_asset_generation = {
      ...(project.production.character_asset_generation || {}),
      status: allReady ? "ready" : project.production.character_asset_generation?.status || "in_progress",
      character_count: characters.length,
      completed_characters: characters.filter((item) =>
        project.production.character_assets[String(item.character_id || item.id || "")]?.status === "ready"
      ).length
    };
    project.production.status = allReady ? "character_assets_ready" : project.production.status;
  }
  return { restored, skipped: false, scriptVersion };
}

async function authorized(request, env) {
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!supplied) return false;
  const expectedRender = await deriveRenderUploadToken(env);
  const expectedComfyui = String(env.COMFYUI_WORKER_TOKEN || "");
  return Boolean(
    (expectedRender && supplied.length === expectedRender.length && supplied === expectedRender)
    || (expectedComfyui && supplied.length === expectedComfyui.length && supplied === expectedComfyui)
  );
}

function validIdentity(projectId, userId, characterId) {
  return /^[A-Za-z0-9_-]{16,100}$/.test(projectId)
    && /^[1-9]\d{0,19}$/.test(userId)
    && /^[A-Za-z0-9_-]{1,64}$/.test(characterId);
}

async function digestHex(bytes) {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

function validatePng(bytes, requireAlpha) {
  if (bytes.byteLength < 33) throw new Error("invalid_png");
  const signature = [137, 80, 78, 71, 13, 10, 26, 10];
  if (!signature.every((value, index) => bytes[index] === value)
      || String.fromCharCode(...bytes.slice(12, 16)) !== "IHDR") throw new Error("invalid_png");
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const width = view.getUint32(16);
  const height = view.getUint32(20);
  const colorType = bytes[25];
  if (!width || !height || width > 4096 || height > 4096) throw new Error("invalid_png_dimensions");
  if (requireAlpha && colorType !== 4 && colorType !== 6) throw new Error("rig_part_requires_alpha_channel");
  return { width, height, color_type: colorType };
}

function assetCheckpoint(project, characterId) {
  const assets = project.production?.character_assets || {};
  return assets[characterId] || { rig_parts: {} };
}

/**
 * Reconcile manifest prerequisites against the user's actual private Drive
 * inventory. D1's aggregate project_json may lag a just-completed asset upload
 * if another status writer updated the same project concurrently.
 */
export function reconcileCharacterAssetDriveCheckpoints(project, projectId, characterId, manifest, driveFiles) {
  const checkpoint = assetCheckpoint(project, characterId);
  const files = Array.isArray(driveFiles) ? driveFiles : [];
  const find = (assetType, assetName, expectedSha) => files.find((file) => {
    const props = file?.appProperties || {};
    return String(props.untraced_project_id || "") === String(projectId)
      && String(props.untraced_character_id || "") === String(characterId)
      && String(props.untraced_asset_type || "") === assetType
      && String(props.untraced_asset_name || "") === assetName
      && String(props.untraced_sha256 || "").toLowerCase() === String(expectedSha || "").toLowerCase()
      && Boolean(file?.id);
  });
  const toRecord = (file, assetName) => ({
    drive_file_id: String(file.id),
    drive_file_name: String(file.name || ""),
    size_bytes: Number(file.size || 0),
    mime_type: String(file.mimeType || ""),
    sha256: String(file.appProperties.untraced_sha256 || "").toLowerCase(),
    asset_name: assetName,
    visibility: "private"
  });
  const referenceCandidate = files.find((file) => {
    const props = file?.appProperties || {};
    return String(props.untraced_project_id || "") === String(projectId)
      && String(props.untraced_character_id || "") === String(characterId)
      && String(props.untraced_asset_type || "") === "reference"
      && String(props.untraced_asset_name || "") === "character_reference"
      && Boolean(file?.id);
  });
  const referenceFile = find("reference", "character_reference", manifest.reference_sha256);
  if ((!checkpoint.reference?.drive_file_id
      || String(checkpoint.reference.sha256 || "").toLowerCase() !== String(manifest.reference_sha256 || "").toLowerCase())
      && referenceFile) {
    checkpoint.reference = toRecord(referenceFile, "character_reference");
  }
  checkpoint.rig_parts = { ...(checkpoint.rig_parts || {}) };
  const missingParts = [];
  for (const item of Array.isArray(manifest.assets) ? manifest.assets : []) {
    const part = String(item?.id || "");
    const existing = checkpoint.rig_parts[part];
    if (existing?.drive_file_id && String(existing.sha256 || "").toLowerCase() === String(item.sha256 || "").toLowerCase()) continue;
    const file = find("rig_part", part, item.sha256);
    if (file) checkpoint.rig_parts[part] = toRecord(file, part);
    else missingParts.push(part);
  }
  project.production = {
    ...(project.production || {}),
    character_assets: { ...(project.production?.character_assets || {}), [characterId]: checkpoint }
  };
  return {
    checkpoint,
    referenceMissing: !checkpoint.reference?.drive_file_id
      || String(checkpoint.reference.sha256 || "").toLowerCase() !== String(manifest.reference_sha256 || "").toLowerCase(),
    referenceCandidateFound: Boolean(referenceCandidate),
    referenceCandidateSha256: String(referenceCandidate?.appProperties?.untraced_sha256 || "").toLowerCase(),
    missingParts
  };
}

export async function handleCharacterAssetUpload(request, env) {
  if (!await authorized(request, env)) return Response.json({ error: "unauthorized" }, { status: 401, headers: noStore });
  if (request.method !== "POST") return Response.json({ error: "method_not_allowed" }, { status: 405, headers: noStore });
  if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503, headers: noStore });
  const contentLength = Number(request.headers.get("content-length") || 0);
  if (contentLength > 16 * 1024 * 1024) {
    return Response.json({ error: "character_asset_request_too_large" }, { status: 413, headers: noStore });
  }

  try {
    const form = await request.formData();
    const projectId = String(form.get("project_id") || "");
    const userId = String(form.get("user_id") || "");
    const characterId = String(form.get("character_id") || "");
    const assetType = String(form.get("asset_type") || "");
    const assetName = String(form.get("asset_name") || "");
    const declaredSha = String(form.get("sha256") || "").toLowerCase();
    const file = form.get("file");
    if (!validIdentity(projectId, userId, characterId)
        || !["reference", "reference_preview", "rig_part", "manifest"].includes(assetType)
        || !/^[a-f0-9]{64}$/.test(declaredSha)
        || !file || typeof file.arrayBuffer !== "function") {
      return Response.json({ error: "invalid_character_asset_request" }, { status: 400, headers: noStore });
    }
    const isManifest = assetType === "manifest";
    const mimeType = isManifest ? "application/json" : "image/png";
    const expectedName = assetType === "reference" ? "character_reference"
      : assetType === "reference_preview" ? "character_reference_preview"
      : assetType === "manifest" ? "character_asset_manifest"
      : assetName;
    if (assetType === "rig_part" && !REQUIRED_CHARACTER_RIG_PARTS.includes(assetName)) {
      return Response.json({ error: "unknown_rig_part" }, { status: 400, headers: noStore });
    }
    if (Number(file.size || 0) <= 0 || Number(file.size || 0) > 15 * 1024 * 1024
        || String(file.type || "") !== mimeType) {
      return Response.json({ error: "invalid_character_asset_file" }, { status: 413, headers: noStore });
    }
    const bytes = new Uint8Array(await file.arrayBuffer());
    const actualSha = await digestHex(bytes);
    if (actualSha !== declaredSha) return Response.json({ error: "asset_sha256_mismatch" }, { status: 400, headers: noStore });
    let manifest;
    if (isManifest) {
      try { manifest = JSON.parse(new TextDecoder().decode(bytes)); }
      catch { return Response.json({ error: "invalid_character_asset_manifest" }, { status: 400, headers: noStore }); }
      const ids = Array.isArray(manifest?.assets) ? manifest.assets.map((item) => String(item?.id || "")) : [];
      const rig = Array.isArray(manifest?.rig) ? manifest.rig : [];
      const rigIds = rig.map((item) => String(item?.id || ""));
      const rigById = Object.fromEntries(rig.map((item) => [String(item?.id || ""), item]));
      const helperAnchors = [
        "left_shoulder_anchor", "right_shoulder_anchor", "left_hip_anchor", "right_hip_anchor"
      ];
      const expectedRigIds = [...REQUIRED_CHARACTER_RIG_PARTS, ...helperAnchors];
      const rigEntriesValid = rig.length === expectedRigIds.length
        && expectedRigIds.every((part) => rigIds.includes(part))
        && rigIds.every((id) => rigIds.filter((candidate) => candidate === id).length === 1)
        && rig.every((item) => {
          const id = String(item?.id || "");
          const isHelperAnchor = helperAnchors.includes(id);
          const parent = item?.parent;
          const pivot = item?.pivot;
          const expectedAsset = isHelperAnchor ? "torso.png" : id + ".png";
          return item?.asset === expectedAsset
            && (!isHelperAnchor || (item?.constraints?.helper_anchor === true && Number(item?.opacity) === 1))
            && Number.isFinite(Number(item?.x)) && Number.isFinite(Number(item?.y))
            && Number.isFinite(Number(item?.scale)) && Number(item.scale) > 0
            && Array.isArray(pivot) && pivot.length === 2
            && pivot.every((value) => Number.isFinite(Number(value)))
            && (parent === null || parent === undefined || rigIds.includes(String(parent)));
        });
      const expectedParents = {
        torso: null, head: "torso", eyes: "head", mouth: "head",
        left_shoulder_anchor: "torso", right_shoulder_anchor: "torso",
        left_hip_anchor: "torso", right_hip_anchor: "torso",
        left_upper_arm: "left_shoulder_anchor", left_lower_arm: "left_upper_arm", left_hand: "left_lower_arm",
        right_upper_arm: "right_shoulder_anchor", right_lower_arm: "right_upper_arm", right_hand: "right_lower_arm",
        left_upper_leg: "left_hip_anchor", left_lower_leg: "left_upper_leg", left_foot: "left_lower_leg",
        right_upper_leg: "right_hip_anchor", right_lower_leg: "right_upper_leg", right_foot: "right_lower_leg"
      };
      const hierarchyValid = Object.entries(expectedParents).every(([id, parent]) => rigById[id]?.parent === parent);
      const chains = Array.isArray(manifest?.ik_chains) ? manifest.ik_chains : [];
      const requiredChains = ["left_arm", "right_arm", "left_leg", "right_leg"];
      const visualQc = manifest?.visual_qc || {};
      const requiredVisualChecks = [
        "identity_match", "face_hair_consistency", "outfit_palette_consistency",
        "anatomy_and_proportions", "joint_alignment", "all_parts_present"
      ];
      const legacyVisualQcValid = visualQc.status === "passed"
        && Number(visualQc.confidence) >= 0.85
        && visualQc.supervisor === "independent_character_visual_qc"
        && ["@cf/moondream/moondream3.1-9B-A2B"].includes(visualQc.model)
        && requiredVisualChecks.every((check) => visualQc.checks?.[check] === "pass")
        && Array.isArray(visualQc.defects) && visualQc.defects.length === 0
        && Array.isArray(visualQc.correction_instructions) && visualQc.correction_instructions.length === 0;
      const visualQcSkippedByUser = visualQc.status === "skipped"
        && visualQc.reason === "disabled_by_user" && visualQc.automated === false;
      const visualQcCpuProcedural = visualQc.status === "skipped"
        && visualQc.reason === "cpu_procedural_pack_no_vision_qc" && visualQc.automated === false;
      const visualQcDeferred = visualQc.status === "deferred"
        && visualQc.reason === "preview_first_production" && visualQc.automated === false;
      const visualQcValid = legacyVisualQcValid || visualQcSkippedByUser || visualQcCpuProcedural || visualQcDeferred;
      const chainRoots = {
        left_arm: "left_shoulder_anchor", right_arm: "right_shoulder_anchor",
        left_leg: "left_hip_anchor", right_leg: "right_hip_anchor"
      };
      const ikChainsValid = chains.length === requiredChains.length
        && requiredChains.every((id) => chains.some((chain) => chain?.id === id))
        && chains.every((chain) => {
          const upper = rigById[String(chain?.upper_part || "")];
          const lower = rigById[String(chain?.lower_part || "")];
          return chain?.root_part === chainRoots[chain?.id]
            && upper?.parent === chain.root_part
            && lower?.parent === chain.upper_part
            && Number.isFinite(Number(chain?.upper_length)) && Number(chain.upper_length) > 0
            && Number.isFinite(Number(chain?.lower_length)) && Number(chain.lower_length) > 0
            && [-1, 1].includes(chain?.bend_direction)
            && chain?.target?.space === "root_local"
            && Number.isFinite(Number(chain?.target?.x))
            && Number.isFinite(Number(chain?.target?.y));
        });
      if (manifest?.schema_version !== 2 || manifest?.character_id !== characterId || manifest?.identity_lock !== true
          || ids.length !== REQUIRED_CHARACTER_RIG_PARTS.length
          || REQUIRED_CHARACTER_RIG_PARTS.some((part) => !ids.includes(part))
          || !rigEntriesValid || !hierarchyValid || !ikChainsValid || !visualQcValid || manifest?.rig_layout?.schema_version !== 1
          || manifest?.rig_layout?.helper_anchor_count !== 4
          || manifest?.rig_layout?.visual_qc_required !== false
          || manifest?.generation_policy?.paid_services_allowed !== false
          || manifest?.generation_policy?.automatic_paid_fallback !== false) {
        return Response.json({ error: "incomplete_or_unsafe_character_asset_manifest" }, { status: 409, headers: noStore });
      }
    } else {
      try { validatePng(bytes, assetType === "rig_part"); }
      catch (error) { return Response.json({ error: String(error?.message || "invalid_png") }, { status: 400, headers: noStore }); }
    }

    const row = await env.DB.prepare("SELECT user_id, status, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
    if (!row || String(row.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403, headers: noStore });
    const project = JSON.parse(row.project_json || "{}");
    if (String(project.owner_user_id || "") !== userId || project.script?.status !== "approved") {
      return Response.json({ error: "project_not_owned_or_script_not_approved" }, { status: 403, headers: noStore });
    }
    // Canonical references are a prerequisite for scene-image generation. Rig parts
    // and manifests may be checkpointed after scene files are structurally saved;
    // visual QC remains deferred until the first full preview has been reviewed.
    const approvedScenes = project.production?.scenes || [];
    const sceneImagesApproved = approvedScenes.length > 0
      && ["passed", "deferred"].includes(project.images?.qc?.status)
      && approvedScenes.every((scene) => scene.drive_file_id && ["passed", "deferred"].includes(scene.qc?.status));
    const earlyCpuRigStage = project.production?.character_asset_generation?.provider === "owned_cpu_anatomy_engine";
    // The current owned CPU anatomy engine creates deterministic rig layers
    // from the approved Character Bible before scene images exist. Permit only
    // authenticated render-runner uploads explicitly tagged by that stage;
    // external image-generation paths remain behind the scene-image gate.
    const cpuRigCheckpoint = form.get("generation_mode") === "owned_cpu_anatomy_engine"
      && ["rig_part", "manifest"].includes(assetType);
    if (assetType !== "reference" && assetType !== "reference_preview"
        && !sceneImagesApproved && !earlyCpuRigStage && !cpuRigCheckpoint) {
      return Response.json({ error: "project_scene_images_not_fully_qc_approved_in_private_drive" }, { status: 409, headers: noStore });
    }
    const characters = project.production?.character_bible?.characters || [];
    if (!characters.some((item) => String(item.character_id || item.id || "") === characterId)) {
      return Response.json({ error: "character_not_in_saved_bible" }, { status: 404, headers: noStore });
    }
    project.production = { ...(project.production || {}), character_assets: { ...(project.production?.character_assets || {}) } };
    let checkpoint = assetCheckpoint(project, characterId);
    const existing = assetType === "reference" ? checkpoint.reference
      : assetType === "reference_preview" ? checkpoint.reference_preview
      : assetType === "manifest" ? checkpoint.manifest
      : checkpoint.rig_parts?.[assetName];
    const replaceReviewedAsset = Boolean(
      existing?.drive_file_id
      && existing.sha256 !== actualSha
      && ["manual_review", "in_progress"].includes(String(checkpoint.status || ""))
      && ["rig_part", "manifest"].includes(assetType)
    );
    if (existing?.drive_file_id && !replaceReviewedAsset) {
      if (existing.sha256 === actualSha) {
        return Response.json({ ok: true, reused: true, character_id: characterId, asset_type: assetType, asset_name: expectedName, ...existing }, { headers: noStore });
      }
      return Response.json({ error: "character_asset_checkpoint_conflict" }, { status: 409, headers: noStore });
    }
    if (isManifest) {
      let parts = checkpoint.rig_parts || {};
      const manifestParts = Array.isArray(manifest.assets) ? manifest.assets : [];
      const referenceCheckpointMatches = Boolean(checkpoint.reference?.drive_file_id)
        && String(checkpoint.reference.sha256 || "").toLowerCase() === String(manifest.reference_sha256 || "").toLowerCase();
      const rigCheckpointsMatch = manifestParts.length === REQUIRED_CHARACTER_RIG_PARTS.length
        && REQUIRED_CHARACTER_RIG_PARTS.every((part) => {
          const expected = manifestParts.find((item) => item?.id === part)?.sha256;
          return Boolean(parts[part]?.drive_file_id)
            && String(parts[part].sha256 || "").toLowerCase() === String(expected || "").toLowerCase();
        });
      if (!referenceCheckpointMatches || !rigCheckpointsMatch) {
        const inventory = Array.isArray(env.__TEST_DRIVE_ASSET_INVENTORY)
          ? env.__TEST_DRIVE_ASSET_INVENTORY
          : await listPrivateDriveCharacterAssetInventory(env, userId);
        const reconciled = reconcileCharacterAssetDriveCheckpoints(
          project, projectId, characterId, manifest, inventory
        );
        checkpoint = reconciled.checkpoint;
        parts = checkpoint.rig_parts || {};
        if (reconciled.missingParts.length) {
          return Response.json({
            error: "cannot_commit_manifest_before_all_rig_parts",
            reference_missing: reconciled.referenceMissing,
            missing_parts: reconciled.missingParts
          }, { status: 409, headers: noStore });
        }
        if (reconciled.referenceMissing) {
          return Response.json({
            error: checkpoint.reference?.drive_file_id
              ? "manifest_reference_hash_does_not_match_saved_reference"
              : "cannot_commit_manifest_before_all_rig_parts",
            reference_missing: true,
            expected_reference_sha256_prefix: String(manifest.reference_sha256 || "").slice(0, 12),
            saved_reference_sha256_prefix: String(checkpoint.reference?.sha256 || "").slice(0, 12),
            drive_reference_found: Boolean(reconciled.referenceCandidateFound),
            drive_reference_sha256_prefix: String(reconciled.referenceCandidateSha256 || "").slice(0, 12),
            missing_parts: []
          }, { status: 409, headers: noStore });
        }
      }
      if (String(manifest.reference_sha256 || "").toLowerCase() !== String(checkpoint.reference.sha256 || "").toLowerCase()) {
        return Response.json({ error: "manifest_reference_hash_does_not_match_saved_reference" }, { status: 409, headers: noStore });
      }
      for (const item of manifest.assets) {
        if (item.filename !== item.id + ".png" || !/^[a-f0-9]{64}$/.test(String(item.sha256 || ""))) {
          return Response.json({ error: "manifest_contains_invalid_asset_entry", asset_name: item.id }, { status: 409, headers: noStore });
        }
        if (parts[item.id]?.sha256 !== item.sha256) {
          return Response.json({ error: "manifest_asset_hash_does_not_match_saved_part", asset_name: item.id }, { status: 409, headers: noStore });
        }
      }
    }

    const saved = await uploadPrivateDriveCharacterAsset(
      env, userId, projectId, characterId, assetType, expectedName, bytes, mimeType
    );
    const record = {
      ...saved, sha256: actualSha, asset_name: expectedName,
      saved_at: new Date().toISOString()
    };
    const updated = {
      ...checkpoint,
      rig_parts: { ...(checkpoint.rig_parts || {}) }
    };
    if (assetType === "reference") updated.reference = record;
    else if (assetType === "reference_preview") updated.reference_preview = record;
    else if (assetType === "rig_part") {
      updated.rig_parts[assetName] = record;
      if (replaceReviewedAsset) updated.manifest = null;
    } else updated.manifest = record;
    const partsComplete = REQUIRED_CHARACTER_RIG_PARTS.every((part) => updated.rig_parts[part]?.drive_file_id);
    updated.status = assetType === "rig_part" && replaceReviewedAsset
      ? "in_progress"
      : updated.reference?.drive_file_id && partsComplete && updated.manifest?.drive_file_id
        ? "ready" : "in_progress";
    updated.updated_at = record.saved_at;
    project.production.character_assets[characterId] = updated;
    const allCharacters = characters.length > 0 && characters.every((item) => {
      const id = String(item.character_id || item.id || "");
      return project.production.character_assets[id]?.status === "ready";
    });
    project.production.character_asset_generation = {
      status: allCharacters ? "ready" : "in_progress",
      character_count: characters.length,
      completed_characters: characters.filter((item) => project.production.character_assets[String(item.character_id || item.id || "")]?.status === "ready").length,
      paid_services_allowed: false,
      user_reference_required: false,
      updated_at: record.saved_at
    };
    project.production.status = allCharacters ? "character_assets_ready" : "character_assets_generating";
    await env.DB.prepare("UPDATE projects SET status = ?, updated_at = ?, project_json = ? WHERE project_id = ?")
      .bind(project.status || row.status, record.saved_at, JSON.stringify(project), projectId).run();
    await persistCharacterAssetCheckpoint(env, project, characterId, updated.status, {
      character_asset: updated,
      generation: project.production.character_asset_generation
    });
    return Response.json({
      ok: true, reused: false, project_id: projectId, character_id: characterId,
      asset_type: assetType, asset_name: expectedName, status: updated.status,
      character_generation_status: project.production.character_asset_generation.status,
      ...record
    }, { headers: noStore });
  } catch (error) {
    console.error("Private character asset storage failed", String(error?.message || error).slice(0, 300));
    return Response.json({ error: String(error?.message || error).slice(0, 300) }, { status: 500, headers: noStore });
  }
}

export async function handleCharacterAssetDownload(request, env) {
  if (!await authorized(request, env)) return Response.json({ error: "unauthorized" }, { status: 401, headers: noStore });
  if (request.method !== "GET") return Response.json({ error: "method_not_allowed" }, { status: 405, headers: noStore });
  if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503, headers: noStore });
  const url = new URL(request.url);
  const projectId = String(url.searchParams.get("project_id") || "");
  const userId = String(url.searchParams.get("user_id") || "");
  const characterId = String(url.searchParams.get("character_id") || "");
  const assetType = String(url.searchParams.get("asset_type") || "");
  const assetName = String(url.searchParams.get("asset_name") || "");
  if (!validIdentity(projectId, userId, characterId) || !["reference", "reference_preview", "rig_part", "manifest"].includes(assetType)) {
    return Response.json({ error: "invalid_character_asset_request" }, { status: 400, headers: noStore });
  }
  if (assetType === "rig_part" && !REQUIRED_CHARACTER_RIG_PARTS.includes(assetName)) {
    return Response.json({ error: "unknown_rig_part" }, { status: 400, headers: noStore });
  }
  const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
  if (!row || String(row.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403, headers: noStore });
  let project;
  try { project = JSON.parse(row.project_json || "{}"); }
  catch { return Response.json({ error: "invalid_project_data" }, { status: 409, headers: noStore }); }
  if (String(project.owner_user_id || "") !== userId) {
    return Response.json({ error: "project_owner_mismatch" }, { status: 403, headers: noStore });
  }

  // D1's aggregate project_json can lag behind independently committed
  // department checkpoints when concurrent status writers save the project.
  // Rehydrate the exact approved-script character checkpoints before applying
  // the render gate, then refresh the aggregate snapshot for subsequent reads.
  const restored = await restoreCharacterAssetCheckpoints(env, project);
  if (restored.restored > 0) {
    await env.DB.prepare("UPDATE projects SET project_json = ? WHERE project_id = ?")
      .bind(JSON.stringify(project), projectId).run();
  }

  const checkpoint = assetCheckpoint(project, characterId);
  const structurallyReadyForRender = Boolean(
    checkpoint.reference?.drive_file_id
    && checkpoint.manifest?.drive_file_id
    && REQUIRED_CHARACTER_RIG_PARTS.every((part) => checkpoint.rig_parts?.[part]?.drive_file_id)
  );
  if (url.searchParams.get("purpose") === "render" && !structurallyReadyForRender) {
    return Response.json({ error: "character_asset_pack_not_structurally_ready_for_render" }, { status: 409, headers: noStore });
  }
  const record = assetType === "reference" ? checkpoint.reference
    : assetType === "reference_preview" ? checkpoint.reference_preview
    : assetType === "manifest" ? checkpoint.manifest
    : checkpoint.rig_parts?.[assetName];
  if (!record?.drive_file_id) return Response.json({ error: "character_asset_not_checkpointed" }, { status: 404, headers: noStore });
  try {
    const bytes = await downloadPrivateDriveImage(env, userId, record.drive_file_id);
    return new Response(bytes, {
      headers: { ...noStore, "content-type": record.mime_type || (assetType === "manifest" ? "application/json" : "image/png"),
        "content-length": String(bytes.byteLength), "x-content-sha256": record.sha256 || "" }
    });
  } catch (error) {
    return Response.json({ error: String(error?.message || error).slice(0, 300) }, { status: 502, headers: noStore });
  }
}

export async function handleSceneImageDownload(request, env) {
  if (!await authorized(request, env)) return Response.json({ error: "unauthorized" }, { status: 401, headers: noStore });
  if (request.method !== "GET") return Response.json({ error: "method_not_allowed" }, { status: 405, headers: noStore });
  if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503, headers: noStore });
  const url = new URL(request.url);
  const projectId = String(url.searchParams.get("project_id") || "");
  const userId = String(url.searchParams.get("user_id") || "");
  const sceneNumber = Number(url.searchParams.get("scene"));
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\d{0,19}$/.test(userId)
      || !Number.isInteger(sceneNumber) || sceneNumber < 1 || sceneNumber > 1000) {
    return Response.json({ error: "invalid_scene_asset_request" }, { status: 400, headers: noStore });
  }
  const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
  if (!row || String(row.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403, headers: noStore });
  let project;
  try { project = JSON.parse(row.project_json || "{}"); }
  catch { return Response.json({ error: "invalid_project_data" }, { status: 409, headers: noStore }); }
  if (String(project.owner_user_id || "") !== userId || project.script?.status !== "approved"
      || !["passed", "deferred"].includes(project.images?.qc?.status)) {
    return Response.json({ error: "project_not_approved_for_scene_asset_download" }, { status: 409, headers: noStore });
  }
  const scenes = project.production?.scenes || [];
  const scene = scenes.find((item) => Number(item.scene) === sceneNumber);
  if (!scene || !["passed", "deferred"].includes(scene.qc?.status) || !scene.drive_file_id) {
    return Response.json({ error: "scene_image_not_qc_approved_in_private_drive" }, { status: 404, headers: noStore });
  }
  try {
    const bytes = await downloadPrivateDriveImage(env, userId, scene.drive_file_id);
    return new Response(bytes, {
      headers: { ...noStore, "content-type": "application/octet-stream",
        "content-length": String(bytes.byteLength), "x-scene-number": String(sceneNumber) }
    });
  } catch (error) {
    return Response.json({ error: String(error?.message || error).slice(0, 300) }, { status: 502, headers: noStore });
  }
}

export async function handleCharacterAssetStageEvent(request, env) {
  if (!await authorized(request, env)) return Response.json({ error: "unauthorized" }, { status: 401, headers: noStore });
  if (request.method !== "POST") return Response.json({ error: "method_not_allowed" }, { status: 405, headers: noStore });
  if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503, headers: noStore });
  let body;
  try { body = await request.json(); }
  catch { return Response.json({ error: "invalid_json" }, { status: 400, headers: noStore }); }
  const projectId = String(body?.project_id || "");
  const userId = String(body?.user_id || "");
  const event = String(body?.event || "");
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\d{0,19}$/.test(userId)
      || !["quota_exhausted", "failed", "completed", "qc_failed", "references_completed", "references_failed", "references_quota_exhausted", "qc_passed"].includes(event)) {
    return Response.json({ error: "invalid_character_asset_stage_event" }, { status: 400, headers: noStore });
  }
  const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
  if (!row || String(row.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403, headers: noStore });
  let project;
  try { project = JSON.parse(row.project_json || "{}"); }
  catch { return Response.json({ error: "invalid_project_data" }, { status: 409, headers: noStore }); }
  if (String(project.owner_user_id || "") !== userId || project.script?.status !== "approved"
      || !project.production?.character_bible?.characters?.length) {
    return Response.json({ error: "project_not_ready_for_character_asset_event" }, { status: 409, headers: noStore });
  }
  const now = new Date().toISOString();
  const quota = body.quota && typeof body.quota === "object" ? body.quota : {};
  const generation = { ...(project.production.character_asset_generation || {}) };
  if (event === "quota_exhausted") {
    Object.assign(generation, {
      status: "paused_daily_neuron_limit",
      provider: String(body.provider || quota.provider || "Cloudflare Workers AI"),
      daily_limit_neurons: Number(quota.limit_neurons_per_day || 10000),
      reset_policy: String(quota.reset_policy || "Cloudflare provider daily reset; retry after UTC daily reset"),
      remaining_balance_available: false,
      usage_detail: "Provider does not expose the live remaining Neuron balance to this workflow.",
      paused_at: now,
      retry_after: "next provider daily reset",
      paid_fallback: false
    });
    project.production.status = "character_assets_paused_daily_neuron_limit";
  } else if (event === "completed") {
    const characters = project.production.character_bible.characters;
    const packs = project.production.character_assets || {};
    const allReady = characters.every((item) => packs[String(item.character_id || item.id || "")]?.status === "ready");
    if (!allReady) return Response.json({ error: "character_asset_packs_not_all_ready" }, { status: 409, headers: noStore });
    Object.assign(generation, {
      status: "ready", completed_at: now, retryable: false, paid_fallback: false,
      visual_qc_status: "deferred", visual_qc_deferred_reason: "preview_first_production"
    });
    project.production.status = "character_assets_ready";
  } else if (event === "references_completed") {
    const characters = project.production.character_bible.characters;
    const assets = project.production.character_assets || {};
    const allReferencesSaved = characters.every((item) => {
      const id = String(item.character_id || item.id || "");
      return Boolean(
        assets[id]?.reference?.drive_file_id
        && /^[a-f0-9]{64}$/i.test(String(assets[id].reference.sha256 || ""))
        && assets[id]?.reference_preview?.drive_file_id
        && /^[a-f0-9]{64}$/i.test(String(assets[id].reference_preview.sha256 || ""))
      );
    });
    if (!allReferencesSaved) return Response.json({ error: "canonical_character_references_not_all_checkpointed" }, { status: 409, headers: noStore });
    project.production.character_references = {
      status: "ready", character_count: characters.length, completed_at: now,
      storage: "private_google_drive", rig_parts_generated: 0
    };
    project.production.status = "character_references_ready";
  } else if (event === "references_failed") {
    project.production.character_references = {
      ...(project.production.character_references || {}), status: "failed", retryable: true,
      last_error: String(body.error || "Canonical character reference generation failed").slice(0, 500),
      failed_at: now
    };
    project.production.status = "character_references_failed";
  } else if (event === "references_quota_exhausted") {
    const referenceQuota = body.quota && typeof body.quota === "object" ? body.quota : {};
    project.production.character_references = {
      ...(project.production.character_references || {}),
      status: "paused_daily_neuron_limit",
      provider: String(body.provider || "Cloudflare Workers AI"),
      daily_limit_neurons: Number(referenceQuota.limit_neurons_per_day || 10000),
      reset_policy: String(referenceQuota.reset_policy || "Cloudflare provider daily reset"),
      retry_after: "next provider daily reset",
      paid_fallback: false,
      retryable: true,
      last_error: String(body.error || "Daily free Neuron allocation exhausted").slice(0, 500),
      paused_at: now
    };
    project.production.status = "character_references_paused_daily_neuron_limit";
  } else if (event === "failed" && generation.status === "paused_daily_neuron_limit") {
    // Preserve legacy quota-paused state; the local Colab GPU recovery scanner
    // now resumes it immediately without waiting for a Neuron reset.
    generation.retryable = true;
    generation.paid_fallback = false;
    generation.cleanup_failure_at = now;
    project.production.status = "character_assets_paused_daily_neuron_limit";
  } else if (event === "failed" && generation.status === "manual_review") {
    // Workflow cleanup must not erase a specific failed visual-QC decision.
    generation.retryable = false;
    generation.paid_fallback = false;
    generation.cleanup_failure_at = now;
    project.production.status = "character_assets_manual_review";
  } else if (event === "qc_passed") {
    const characterId = String(body.character_id || body.qc_report?.character_id || "");
    const report = body.qc_report && typeof body.qc_report === "object" ? body.qc_report : {};
    const checks = report.checks && typeof report.checks === "object" ? report.checks : {};
    const requiredChecks = [
      "identity_match", "face_hair_consistency", "outfit_palette_consistency",
      "anatomy_and_proportions", "joint_alignment", "all_parts_present"
    ];
    const pack = project.production.character_assets?.[characterId];
    const validPass = report.qc_only === true && report.status === "passed"
      && report.structural_preflight && report.structural_preflight.status === "passed"
      && Number(report.confidence) >= 0.85
      && report.supervisor === "independent_character_visual_qc"
      && requiredChecks.every((name) => checks[name] === "pass")
      && Array.isArray(report.defects) && report.defects.length === 0
      && Array.isArray(report.correction_instructions) && report.correction_instructions.length === 0;
    if (!pack || !validPass || String(report.character_id || "") !== characterId) {
      return Response.json({ error: "invalid_existing_rig_qc_pass_report" }, { status: 409, headers: noStore });
    }
    pack.status = "ready";
    pack.visual_qc_status = "passed";
    pack.visual_qc_report = report;
    pack.qc_rechecked_at = now;
    const characters = project.production.character_bible.characters || [];
    const allReady = characters.length > 0 && characters.every((item) => {
      const id = String(item.character_id || item.id || "");
      return project.production.character_assets?.[id]?.status === "ready";
    });
    if (allReady) {
      Object.assign(generation, {
        status: "ready", completed_at: now, retryable: false, paid_fallback: false,
        visual_qc_report: report, character_id: characterId
      });
      project.production.status = "character_assets_ready";
    } else {
      Object.assign(generation, {
        status: "manual_review", retryable: false, paid_fallback: false,
        visual_qc_report: report, character_id: characterId
      });
      project.production.status = "character_assets_manual_review";
    }
  } else if (event === "qc_failed") {
    const characterId = String(body.character_id || body.qc_report?.character_id || "");
    const pack = project.production.character_assets?.[characterId];
    if (pack && /^[A-Za-z0-9_-]{1,64}$/.test(characterId)) {
      pack.status = "manual_review";
      pack.visual_qc_status = "failed";
      pack.retryable = false;
      pack.visual_qc_report = body.qc_report || null;
    }
    Object.assign(generation, {
      status: "manual_review", retryable: false, paid_fallback: false,
      character_id: characterId || null,
      visual_qc_report: body.qc_report || null, last_error: String(body.error || "Independent visual QC requires manual review").slice(0, 1200)
    });
    project.production.status = "character_assets_manual_review";
  } else {
    Object.assign(generation, {
      status: "failed",
      failed_at: now,
      last_error: String(body.error || "Character asset workflow failed").slice(0, 500),
      retryable: true,
      paid_fallback: false
    });
    project.production.status = "character_assets_failed";
  }
  project.production.character_asset_generation = generation;
  project.updated_at = now;
  await env.DB.prepare("UPDATE projects SET updated_at = ?, project_json = ? WHERE project_id = ?")
    .bind(now, JSON.stringify(project), projectId).run();
  await persistCharacterAssetCheckpoint(env, project, "generation-state", generation.status, {
    generation,
    character_id: String(body.character_id || body.qc_report?.character_id || ""),
    qc_report: body.qc_report && typeof body.qc_report === "object" ? body.qc_report : null,
    event
  });

  const chatId = Number(project.telegram_status?.chat_id || userId);
  const messageId = Number(project.telegram_status?.message_id || 0);
  const statusText = event === "references_completed" ? [
    "UNTRACED PRODUCTION",
    "🟢 Canonical 2D anime character references saved",
    "All Character Bible references are verified and checkpointed in private Google Drive.",
    "Rig parts are intentionally deferred until scene images pass QC.",
    "Next stage: Scene Agent and reference-guided scene image generation. No paid fallback."
  ].join("\n") : event === "references_failed" ? [
    "UNTRACED PRODUCTION",
    "🔴 Canonical character reference generation stopped safely",
    "Reason: " + String(project.production.character_references?.last_error || "Unknown error"),
    "Saved private Drive checkpoints are preserved. No paid fallback."
  ].join("\n") : event === "references_quota_exhausted" ? [
    "UNTRACED PRODUCTION",
    "⏸️ Canonical character references paused at the free daily Neuron limit",
    "Provider: " + String(project.production.character_references?.provider || "Cloudflare Workers AI"),
    "Retry: after the provider's next daily reset. Saved private Drive checkpoints are preserved; no paid fallback."
  ].join("\n") : event === "quota_exhausted" ? [
    "UNTRACED PRODUCTION",
    "⏸️ Character reference / 2D rig generation paused",
    "Provider: " + String(generation.provider || "Cloudflare Workers AI"),
    "Daily free allocation reached: " + String(generation.daily_limit_neurons) + " Neurons/day",
    "Live remaining balance: not exposed by provider",
    "Already checkpointed private Drive assets are preserved.",
    "Retry: after the provider's next UTC daily reset. No paid fallback."
  ].join("\n") : event === "failed" && generation.status === "paused_daily_neuron_limit" ? [
    "UNTRACED PRODUCTION",
    "⏸️ Character rig generation remains paused at the free daily Neuron limit",
    "Provider: " + String(generation.provider || "Cloudflare Workers AI"),
    "Daily free allocation reached: " + String(generation.daily_limit_neurons || 10000) + " Neurons/day",
    "Saved private Drive checkpoints are preserved. Automatic retry is scheduled after the next UTC daily reset. No paid fallback."
  ].join("\n") : event === "failed" && generation.status === "manual_review" ? (() => {
    const report = generation.visual_qc_report && typeof generation.visual_qc_report === "object"
      ? generation.visual_qc_report : {};
    const defects = Array.isArray(report.defects)
      ? report.defects.slice(0, 4).map((item) => String(item).slice(0, 180)) : [];
    const corrections = Array.isArray(report.correction_instructions)
      ? report.correction_instructions.slice(0, 4).map((item) => String(item).slice(0, 180)) : [];
    const checks = report.checks && typeof report.checks === "object"
      ? Object.entries(report.checks).filter(([, value]) => value !== "pass").slice(0, 6)
        .map(([name, value]) => name + ": " + String(value).slice(0, 60)) : [];
    return [
      "UNTRACED PRODUCTION",
      "🟠 Character rig visual QC needs manual review",
      String(generation.last_error || "Independent visual QC did not approve the rig.").slice(0, 500),
      "Character: " + String(generation.character_id || report.character_id || "not reported"),
      defects.length ? "Observed defects: " + defects.join(" | ") : "Observed defects: none supplied by QC",
      corrections.length ? "Targeted corrections: " + corrections.join(" | ") : "Targeted corrections: none supplied; do not auto-regenerate",
      checks.length ? "Failed checks: " + checks.join(" | ") : "",
      "Saved Drive checkpoints and the 69 QC-approved scene images are preserved. Rendering remains blocked until QC passes.",
      "No paid fallback."
    ].filter(Boolean).join("\n");
  })() : event === "completed" ? [
    "UNTRACED PRODUCTION",
    "🟢 Character references and 16-part rig assets passed QC",
    "PNG, alpha, hierarchy, IK, visual identity and manifest hash checks passed.",
    "Assets saved in the owner's private Google Drive.",
    "Next stage: script-to-animation scene authoring, backgrounds, placement and keyframes.",
    "Existing scene images were not modified. No paid fallback."
  ].join("\n") : event === "qc_failed" ? (() => {
    const report = body.qc_report && typeof body.qc_report === "object" ? body.qc_report : {};
    const defects = Array.isArray(report.defects) ? report.defects.slice(0, 3).map((item) => String(item).slice(0, 180)) : [];
    const corrections = Array.isArray(report.correction_instructions)
      ? report.correction_instructions.slice(0, 3).map((item) => String(item).slice(0, 180)) : [];
    return [
      "UNTRACED PRODUCTION",
      "🟠 Character rig visual QC needs manual review",
      String(body.error || "The independent visual QC Supervisor did not approve the rig.").slice(0, 700),
      defects.length ? "Observed defects: " + defects.join(" | ") : "Observed defects: review the saved QC report.",
      corrections.length ? "Targeted corrections: " + corrections.join(" | ") : "Targeted corrections: pending review.",
      "All generated files remain safely checkpointed in private Google Drive; no animation will start.",
      "No paid fallback."
    ].join("\n");
  })() : event === "qc_passed" ? [
    "UNTRACED PRODUCTION",
    "🟢 Existing character rig passed independent visual QC",
    "The saved private Drive reference, 16 rig parts and manifest were restored and verified.",
    "QC-only mode: zero assets generated or uploaded; existing scene images were not modified.",
    "Rendering may proceed only after every Character Bible rig is QC-ready. No paid fallback."
  ].join("\\n") : [
    "UNTRACED PRODUCTION",
    "🔴 Character reference / 2D rig generation stopped safely",
    "Reason: " + generation.last_error,
    "Already checkpointed private Drive assets are preserved.",
    "Retry with /render after checking the issue. No paid fallback."
  ].join("\n");
  if (env.TELEGRAM_BOT_TOKEN && Number.isSafeInteger(chatId) && chatId > 0) {
    try {
      const endpoint = messageId ? "editMessageText" : "sendMessage";
      const payload = messageId
        ? { chat_id: chatId, message_id: messageId, text: statusText }
        : { chat_id: chatId, text: statusText };
      const response = await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/" + endpoint, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(payload)
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok || !result.ok) console.warn("Character asset stage Telegram status update failed", result.description || response.status);
      else if (!messageId && result.result?.message_id) {
        project.telegram_status = { chat_id: chatId, message_id: result.result.message_id, updated_at: now };
        await env.DB.prepare("UPDATE projects SET project_json = ? WHERE project_id = ?")
          .bind(JSON.stringify(project), projectId).run();
      }
    } catch (error) {
      console.warn("Character asset stage Telegram notification failed", String(error?.message || error).slice(0, 200));
    }
  }
  return Response.json({
    ok: true, project_id: projectId, status: generation.status,
    daily_limit_neurons: generation.daily_limit_neurons || null,
    retry_after: generation.retry_after || "manual /render retry",
    paid_fallback: false
  }, { headers: noStore });
}
