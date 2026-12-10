import { downloadPrivateDriveImage, uploadPrivateDriveImage, deriveRenderUploadToken } from "./youtube_publishing.js";

function jsonError(error, status = 400) {
  return Response.json({ error: String(error).slice(0, 400) }, { status });
}
function bearer(request) {
  return String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
}
async function authorized(request, env) {
  const expected = String(env.COMFYUI_WORKER_TOKEN || "");
  const supplied = bearer(request);
  if (!expected || !supplied || supplied.length !== expected.length) return false;
  let diff = 0;
  for (let i = 0; i < expected.length; i += 1) diff |= expected.charCodeAt(i) ^ supplied.charCodeAt(i);
  return diff === 0;
}
async function authorizedRender(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = bearer(request);
  return Boolean(expected && supplied && supplied.length === expected.length && supplied === expected);
}

function imageMime(bytes) {
  if (bytes.length >= 8 && bytes[0] === 137 && bytes[1] === 80 && bytes[2] === 78 && bytes[3] === 71
      && bytes[4] === 13 && bytes[5] === 10 && bytes[6] === 26 && bytes[7] === 10) return "image/png";
  if (bytes.length >= 3 && bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255) return "image/jpeg";
  if (bytes.length >= 12 && String.fromCharCode(...bytes.slice(0, 4)) === "RIFF"
      && String.fromCharCode(...bytes.slice(8, 12)) === "WEBP") return "image/webp";
  return "";
}
async function sha256(bytes) {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map((value) => value.toString(16).padStart(2, "0")).join("");
}
function referenceIdsForScene(project, scene) {
  const bible = project.production?.character_bible || {};
  const names = Array.isArray(scene.characters) ? scene.characters.map(String) : [];
  const allCharacters = bible.characters || [];
  const unmatched = names.filter((name) =>
    !allCharacters.some((character) => name === String(character.id || "") || name === String(character.name || ""))
  );
  if (unmatched.length) throw new Error("Scene " + scene.scene + " references characters missing from the Character Bible: " + unmatched.join(", "));
  let records = allCharacters.filter((character) =>
    names.includes(String(character.id || "")) || names.includes(String(character.name || ""))
  );
  if (!records.length && allCharacters.length <= 4) records = allCharacters;
  if (!records.length && allCharacters.length > 4) {
    throw new Error("Scene " + scene.scene + " must identify its locked characters before ComfyUI generation.");
  }
  if (records.length > 4) throw new Error("A ComfyUI scene cannot use more than four locked character references.");
  return records.map((character) => {
    const id = String(character.character_id || character.id || "");
    const reference = project.production?.character_assets?.[id]?.reference_preview;
    if (!reference?.drive_file_id) throw new Error("Missing private Drive character reference for " + (character.name || id));
    return String(reference.drive_file_id);
  });
}

export async function enqueueComfyuiSceneJobs(env, project, scenes) {
  if (!env.DB || !env.COMFYUI_WORKER_TOKEN) throw new Error("ComfyUI worker token is not configured.");
  const now = new Date().toISOString();
  let inserted = 0;
  for (const scene of scenes) {
    if (scene.drive_file_id && scene.qc?.status === "passed") continue;
    if (scene.drive_file_id) continue;
    const bible = project.production?.character_bible || {};
    const names = Array.isArray(scene.characters) ? scene.characters.map(String) : [];
    let characterRecords = (bible.characters || []).filter((character) =>
      names.includes(String(character.id || "")) || names.includes(String(character.name || ""))
    );
    if (!characterRecords.length && (bible.characters || []).length <= 4) characterRecords = bible.characters || [];
    const characterDescriptions = characterRecords.map((character) =>
      [character.name, character.age_range, character.face_and_hair, character.body_and_posture, character.fixed_costume, character.distinctive_details].filter(Boolean).join(", ")
    );
    const prompt = [
      "Premium hand-drawn 2D anime film keyframe, not a vector illustration. Refined expressive character line art, dimensional cel shading, detailed hair strands and fabric folds, painterly environment, cinematic colour grading, atmospheric perspective and believable depth.",
      bible.visual_style || "consistent premium 2D anime film art direction with hand-drawn characters and painterly backgrounds",
      characterDescriptions.length ? "LOCKED CHARACTER MODEL — reproduce exactly: " + characterDescriptions.join("; ") : "",
      "COMPOSITION: clear foreground, active midground and detailed background; natural perspective; readable silhouette; motivated light and cast shadows; coherent anatomy; one specific action frozen at its most expressive instant.",
      scene.location || "",
      String(scene.image_prompt || "").trim(),
      (scene.negative_prompt || bible.global_negative_prompt) ? "STRICT NEGATIVE GUIDANCE: " + [scene.negative_prompt, bible.global_negative_prompt].filter(Boolean).join(", ") : "",
      "One coherent cinematic frame. No collage, duplicate people, broken anatomy, floating limbs, captions, lettering or watermark."
    ].filter(Boolean).join(" ").slice(0, 2048);
    if (!String(scene.image_prompt || "").trim()) throw new Error("Scene " + scene.scene + " has no approved image prompt.");
    const refs = referenceIdsForScene(project, scene);
    const idDigest = await sha256(new TextEncoder().encode(project.project_id + ":" + Number(scene.scene)));
    const jobId = "cui_" + idDigest.slice(0, 40);
    const result = await env.DB.prepare(
      "INSERT OR IGNORE INTO comfyui_scene_jobs (job_id, project_id, user_id, scene_number, prompt, reference_drive_file_ids_json, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)"
    ).bind(jobId, project.project_id, String(project.owner_user_id), Number(scene.scene), prompt, JSON.stringify(refs), now, now).run();
    inserted += Number(result?.meta?.changes || 0);
  }
  const state = await env.DB.prepare(
    "SELECT SUM(CASE WHEN status IN ('queued','claimed') THEN 1 ELSE 0 END) AS pending, SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed, COUNT(*) AS total FROM comfyui_scene_jobs WHERE project_id = ?"
  ).bind(project.project_id).first();
  return { inserted, pending: Number(state?.pending || 0), failed: Number(state?.failed || 0), total: Number(state?.total || 0) };
}

export async function handleComfyuiQueueRequest(request, env) {
  const url = new URL(request.url);
  if (!url.pathname.startsWith("/internal/comfyui/")) return null;
  const isCharacterEnqueue = url.pathname === "/internal/comfyui/character/enqueue";
  const isCharacterStatus = url.pathname === "/internal/comfyui/character/status";
  const workerAuth = await authorized(request, env);
  const renderAuth = (isCharacterEnqueue || isCharacterStatus) && await authorizedRender(request, env);
  if (!workerAuth && !renderAuth) return jsonError("unauthorized", 401);
  if (!env.DB) return jsonError("database_unavailable", 503);

  if (request.method === "POST" && isCharacterEnqueue) {
    let body;
    try { body = await request.json(); } catch { return jsonError("invalid_json", 400); }
    const payload = body?.payload;
    const project = payload?.project;
    const projectId = String(body?.project_id || project?.project_id || "");
    const userId = String(project?.owner_user_id || "");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d{1,20}$/.test(userId)
        || String(project?.project_id || "") !== projectId || project?.script?.status !== "approved") {
      return jsonError("invalid_or_unapproved_character_project", 400);
    }
    const scenes = project.production?.scenes || [];
    if (!Array.isArray(scenes) || !scenes.length
        || project.images?.qc?.status !== "passed"
        || scenes.some((scene) => !scene.drive_file_id || scene.qc?.status !== "passed")) {
      return jsonError("scene_images_not_fully_qc_approved", 409);
    }
    const qcOnly = payload?.qc_only === true;
    if (qcOnly) {
      const characterId = String(payload?.character_id || "");
      const pack = project.production?.character_assets?.[characterId];
      const requiredParts = [
        "head", "torso", "left_upper_arm", "left_lower_arm", "left_hand",
        "right_upper_arm", "right_lower_arm", "right_hand",
        "left_upper_leg", "left_lower_leg", "left_foot",
        "right_upper_leg", "right_lower_leg", "right_foot", "eyes", "mouth"
      ];
      const validCheckpoint = (record) => Boolean(
        record?.drive_file_id && /^[a-f0-9]{64}$/i.test(String(record?.sha256 || ""))
      );
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(characterId)
          || !pack || !["manual_review", "in_progress"].includes(String(pack.status || ""))
          || !validCheckpoint(pack.reference) || !validCheckpoint(pack.manifest)
          || requiredParts.some((part) => !validCheckpoint(pack.rig_parts?.[part]))) {
        return jsonError("qc_only_requires_complete_existing_non_ready_rig_checkpoints", 409);
      }
    }
    const payloadJson = JSON.stringify(payload);
    if (payloadJson.length > 1_500_000) return jsonError("character_payload_too_large", 413);
    const jobId = "ccu_" + (await sha256(new TextEncoder().encode(projectId))).slice(0, 40);
    const now = new Date().toISOString();
    await env.DB.prepare(
      "INSERT INTO comfyui_character_jobs (job_id, project_id, user_id, payload_json, status, created_at, updated_at) VALUES (?, ?, ?, ?, 'queued', ?, ?) ON CONFLICT(project_id) DO UPDATE SET payload_json=excluded.payload_json, status='queued', attempts=0, claim_token=NULL, lease_expires_at=NULL, error=NULL, updated_at=excluded.updated_at WHERE comfyui_character_jobs.status IN ('failed','completed')"
    ).bind(jobId, projectId, userId, payloadJson, now, now).run();
    const state = await env.DB.prepare(
      "SELECT job_id, status, error, updated_at FROM comfyui_character_jobs WHERE project_id=?"
    ).bind(projectId).first();
    if (!state) return jsonError("character_job_enqueue_failed", 500);
    return Response.json({ ok: true, job_id: state.job_id, status: state.status, error: state.error || null });
  }

  if (request.method === "GET" && isCharacterStatus) {
    const projectId = String(url.searchParams.get("project_id") || "");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId)) return jsonError("invalid_project_id", 400);
    const state = await env.DB.prepare(
      "SELECT job_id, status, error, result_json, updated_at FROM comfyui_character_jobs WHERE project_id=?"
    ).bind(projectId).first();
    if (!state) return jsonError("character_job_not_found", 404);
    return Response.json({
      job_id: state.job_id, status: state.status, error: state.error || null,
      result: state.result_json ? JSON.parse(state.result_json) : null, updated_at: state.updated_at
    });
  }

  if (!workerAuth) return jsonError("worker_token_required", 401);

  if (request.method === "POST" && url.pathname === "/internal/comfyui/character/requeue") {
    let body;
    try { body = await request.json(); } catch { return jsonError("invalid_json", 400); }
    const projectId = String(body?.project_id || "");
    const jobId = String(body?.job_id || "");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^ccu_[a-f0-9]{40}$/.test(jobId)) {
      return jsonError("invalid_character_job_requeue", 400);
    }
    const now = new Date().toISOString();
    const saved = await env.DB.prepare(
      "UPDATE comfyui_character_jobs SET status='queued', attempts=MAX(0, attempts-1), error='Recovered orphaned Colab claim; queued for worker retry', claim_token=NULL, lease_expires_at=NULL, updated_at=? WHERE job_id=? AND project_id=? AND status='claimed'"
    ).bind(now, jobId, projectId).run();
    if (!saved?.meta?.changes) return jsonError("character_job_not_claimed", 409);
    return Response.json({ ok: true, status: "queued", job_id: jobId });
  }

  if (request.method === "GET" && url.pathname === "/internal/comfyui/character/claim") {
    const projectId = String(url.searchParams.get("project_id") || "");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId)) return jsonError("invalid_project_id", 400);
    const now = new Date().toISOString();
    await env.DB.prepare(
      "UPDATE comfyui_character_jobs SET status='failed', error='Colab character job lease expired after maximum attempts', claim_token=NULL, lease_expires_at=NULL, updated_at=? WHERE project_id=? AND status='claimed' AND julianday(lease_expires_at) < julianday('now') AND attempts >= 3"
    ).bind(now, projectId).run();
    const claimToken = crypto.randomUUID();
    const lease = new Date(Date.now() + 360 * 60 * 1000).toISOString();
    const job = await env.DB.prepare(
      "UPDATE comfyui_character_jobs SET status='claimed', attempts=attempts+1, claim_token=?, lease_expires_at=?, updated_at=? WHERE job_id=(SELECT job_id FROM comfyui_character_jobs WHERE project_id=? AND attempts < 3 AND (status='queued' OR (status='claimed' AND julianday(lease_expires_at) < julianday('now'))) ORDER BY created_at LIMIT 1) RETURNING job_id, project_id, user_id, payload_json, attempts"
    ).bind(claimToken, lease, now, projectId).first();
    if (!job) return Response.json({ job: null });

    // The queued payload is only a request snapshot. Character parts are
    // checkpointed independently to projects.project_json as they reach Drive,
    // so always hydrate the project after claiming to make retries resumable.
    const projectRow = await env.DB.prepare(
      "SELECT user_id, project_json FROM projects WHERE project_id=?"
    ).bind(projectId).first();
    let latestProject;
    try {
      if (!projectRow || String(projectRow.user_id) !== String(job.user_id)) {
        throw new Error("character_job_project_owner_mismatch");
      }
      latestProject = JSON.parse(projectRow.project_json || "{}");
      if (String(latestProject.project_id || "") !== projectId
          || String(latestProject.owner_user_id || "") !== String(job.user_id)) {
        throw new Error("character_job_project_identity_mismatch");
      }
      if (latestProject.script?.status !== "approved"
          || latestProject.images?.qc?.status !== "passed"
          || !Array.isArray(latestProject.production?.scenes)
          || !latestProject.production.scenes.length
          || latestProject.production.scenes.some((scene) => !scene.drive_file_id || scene.qc?.status !== "passed")) {
        throw new Error("character_job_project_is_no_longer_production_ready");
      }
    } catch (error) {
      const message = String(error?.message || "character_job_project_refresh_failed").slice(0, 400);
      await env.DB.prepare(
        "UPDATE comfyui_character_jobs SET status='failed', error=?, claim_token=NULL, lease_expires_at=NULL, updated_at=? WHERE job_id=? AND status='claimed' AND claim_token=?"
      ).bind(message, new Date().toISOString(), job.job_id, claimToken).run();
      return jsonError(message, /owner_mismatch|identity_mismatch/.test(message) ? 403 : 409);
    }

    let queuedPayload;
    try {
      queuedPayload = JSON.parse(job.payload_json || "{}");
      if (!queuedPayload || typeof queuedPayload !== "object" || Array.isArray(queuedPayload)) {
        throw new Error("invalid_character_job_payload");
      }
    } catch {
      await env.DB.prepare(
        "UPDATE comfyui_character_jobs SET status='failed', error='invalid_character_job_payload', claim_token=NULL, lease_expires_at=NULL, updated_at=? WHERE job_id=? AND status='claimed' AND claim_token=?"
      ).bind(new Date().toISOString(), job.job_id, claimToken).run();
      return jsonError("invalid_character_job_payload", 409);
    }

    // Revalidate QC-only requests against the fresh checkpoint manifest too.
    if (queuedPayload.qc_only === true) {
      const characterId = String(queuedPayload.character_id || "");
      const pack = latestProject.production?.character_assets?.[characterId];
      const requiredParts = [
        "head", "torso", "left_upper_arm", "left_lower_arm", "left_hand",
        "right_upper_arm", "right_lower_arm", "right_hand",
        "left_upper_leg", "left_lower_leg", "left_foot",
        "right_upper_leg", "right_lower_leg", "right_foot", "eyes", "mouth"
      ];
      const validCheckpoint = (record) => Boolean(
        record?.drive_file_id && /^[a-f0-9]{64}$/i.test(String(record?.sha256 || ""))
      );
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(characterId)
          || !pack || !["manual_review", "in_progress"].includes(String(pack.status || ""))
          || !validCheckpoint(pack.reference) || !validCheckpoint(pack.manifest)
          || requiredParts.some((part) => !validCheckpoint(pack.rig_parts?.[part]))) {
        await env.DB.prepare(
          "UPDATE comfyui_character_jobs SET status='failed', error='qc_only_requires_complete_existing_non_ready_rig_checkpoints', claim_token=NULL, lease_expires_at=NULL, updated_at=? WHERE job_id=? AND status='claimed' AND claim_token=?"
        ).bind(new Date().toISOString(), job.job_id, claimToken).run();
        return jsonError("qc_only_requires_complete_existing_non_ready_rig_checkpoints", 409);
      }
    }

    return Response.json({ job: {
      job_id: job.job_id, project_id: job.project_id, user_id: job.user_id,
      payload: { ...queuedPayload, project: latestProject }, attempts: Number(job.attempts),
      claim_token: claimToken, lease_expires_at: lease
    } });
  }

  if (request.method === "POST" && url.pathname === "/internal/comfyui/character/complete") {
    let body;
    try { body = await request.json(); } catch { return jsonError("invalid_json", 400); }
    const jobId = String(body?.job_id || "");
    const claimToken = String(body?.claim_token || "");
    const resultJson = JSON.stringify(body?.result || {});
    if (!/^ccu_[a-f0-9]{40}$/.test(jobId) || !claimToken || resultJson.length > 100_000) {
      return jsonError("invalid_character_job_completion", 400);
    }
    const now = new Date().toISOString();
    const saved = await env.DB.prepare(
      "UPDATE comfyui_character_jobs SET status='completed', result_json=?, error=NULL, claim_token=NULL, lease_expires_at=NULL, updated_at=? WHERE job_id=? AND status='claimed' AND claim_token=?"
    ).bind(resultJson, now, jobId, claimToken).run();
    if (!saved?.meta?.changes) return jsonError("stale_or_invalid_character_claim", 409);
    return Response.json({ ok: true, status: "completed" });
  }

  if (request.method === "POST" && url.pathname === "/internal/comfyui/character/fail") {
    let body;
    try { body = await request.json(); } catch { return jsonError("invalid_json", 400); }
    const jobId = String(body?.job_id || "");
    const claimToken = String(body?.claim_token || "");
    const error = String(body?.error || "Local Colab character generation failed").slice(0, 500);
    const terminal = body?.terminal === true;
    if (!/^ccu_[a-f0-9]{40}$/.test(jobId) || !claimToken) return jsonError("invalid_character_job_claim", 400);
    const now = new Date().toISOString();
    const saved = await env.DB.prepare(
      "UPDATE comfyui_character_jobs SET status=CASE WHEN ?=1 OR attempts >= 3 THEN 'failed' ELSE 'queued' END, error=?, claim_token=NULL, lease_expires_at=NULL, updated_at=? WHERE job_id=? AND status='claimed' AND claim_token=?"
    ).bind(terminal ? 1 : 0, error, now, jobId, claimToken).run();
    if (!saved?.meta?.changes) return jsonError("stale_or_invalid_character_claim", 409);
    return Response.json({ ok: true, status: "retry_queued_or_failed" });
  }

  if (request.method === "GET" && url.pathname === "/internal/comfyui/claim") {
    const projectId = String(url.searchParams.get("project_id") || "");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId)) return jsonError("invalid_project_id", 400);
    const now = new Date().toISOString();
    await env.DB.prepare(
      "UPDATE comfyui_scene_jobs SET status='failed', error='claim lease expired after maximum attempts', updated_at=? WHERE project_id=? AND status='claimed' AND julianday(lease_expires_at) < julianday('now') AND attempts >= 3"
    ).bind(now, projectId).run();
    const claimToken = crypto.randomUUID();
    const lease = new Date(Date.now() + 25 * 60 * 1000).toISOString();
    const job = await env.DB.prepare(
      "UPDATE comfyui_scene_jobs SET status='claimed', attempts=attempts+1, claim_token=?, lease_expires_at=?, updated_at=? WHERE job_id=(SELECT job_id FROM comfyui_scene_jobs WHERE project_id=? AND attempts < 3 AND (status='queued' OR (status='claimed' AND julianday(lease_expires_at) < julianday('now'))) ORDER BY created_at LIMIT 1) RETURNING job_id, project_id, user_id, scene_number, prompt, reference_drive_file_ids_json, attempts"
    ).bind(claimToken, lease, now, projectId).first();
    if (!job) return Response.json({ job: null });
    return Response.json({ job: {
      job_id: job.job_id, project_id: job.project_id, user_id: job.user_id,
      scene_number: Number(job.scene_number), prompt: job.prompt,
      reference_drive_file_ids: JSON.parse(job.reference_drive_file_ids_json || "[]"),
      attempts: Number(job.attempts), claim_token: claimToken, lease_expires_at: lease
    } });
  }

  if (request.method === "GET" && url.pathname === "/internal/comfyui/reference") {
    const projectId = String(url.searchParams.get("project_id") || "");
    const userId = String(url.searchParams.get("user_id") || "");
    const fileId = String(url.searchParams.get("file_id") || "");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d{1,20}$/.test(userId) || !/^[A-Za-z0-9_-]{10,}$/.test(fileId)) {
      return jsonError("invalid_reference_request", 400);
    }
    const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id=?").bind(projectId).first();
    if (!row || String(row.user_id) !== userId) return jsonError("project_owner_mismatch", 403);
    const project = JSON.parse(row.project_json || "{}");
    const assets = Object.values(project.production?.character_assets || {});
    const allowed = assets.some((asset) => String(asset.reference_preview?.drive_file_id || "") === fileId);
    if (!allowed) return jsonError("reference_not_in_project_character_bible", 403);
    const bytes = await downloadPrivateDriveImage(env, userId, fileId);
    const mime = imageMime(bytes);
    if (!mime) return jsonError("stored_character_reference_is_not_a_supported_image", 415);
    return new Response(bytes, { headers: { "content-type": mime, "cache-control": "no-store" } });
  }

  if (request.method === "POST" && url.pathname === "/internal/comfyui/fail") {
    let body;
    try { body = await request.json(); } catch { return jsonError("invalid_json", 400); }
    const jobId = String(body?.job_id || "");
    const claimToken = String(body?.claim_token || "");
    const error = String(body?.error || "ComfyUI generation failed").slice(0, 500);
    if (!/^cui_[a-f0-9]{40}$/.test(jobId) || !claimToken) return jsonError("invalid_job_claim", 400);
    const now = new Date().toISOString();
    const result = await env.DB.prepare(
      "UPDATE comfyui_scene_jobs SET status=CASE WHEN attempts < 3 THEN 'queued' ELSE 'failed' END, claim_token=NULL, lease_expires_at=NULL, error=?, updated_at=? WHERE job_id=? AND status='claimed' AND claim_token=?"
    ).bind(error, now, jobId, claimToken).run();
    if (!result?.meta?.changes) return jsonError("stale_or_invalid_claim", 409);
    return Response.json({ ok: true, status: "retry_queued_or_failed" });
  }

  if (request.method === "POST" && url.pathname === "/internal/comfyui/complete") {
    const declared = Number(request.headers.get("content-length") || 0);
    if (declared > 16 * 1024 * 1024) return jsonError("image_too_large", 413);
    let form;
    try { form = await request.formData(); } catch { return jsonError("invalid_multipart", 400); }
    const jobId = String(form.get("job_id") || "");
    const claimToken = String(form.get("claim_token") || "");
    const file = form.get("image");
    const testMode = String(form.get("test_mode") || "") === "1";
    if (!/^cui_[a-f0-9]{40}$/.test(jobId) || !claimToken || !file || typeof file.arrayBuffer !== "function") {
      return jsonError("invalid_job_completion", 400);
    }
    if (Number(file.size || 0) < 8192 || Number(file.size || 0) > 15 * 1024 * 1024) return jsonError("image_size_out_of_range", 413);
    const job = await env.DB.prepare(
      "SELECT project_id, user_id, scene_number FROM comfyui_scene_jobs WHERE job_id=? AND status='claimed' AND claim_token=?"
    ).bind(jobId, claimToken).first();
    if (!job) return jsonError("stale_or_invalid_claim", 409);
    const bytes = new Uint8Array(await file.arrayBuffer());
    const mime = imageMime(bytes);
    if (!mime || String(file.type || "").toLowerCase() !== mime) return jsonError("image_signature_or_mime_mismatch", 415);
    const projectRow = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id=?").bind(job.project_id).first();
    if (!projectRow || String(projectRow.user_id) !== String(job.user_id)) return jsonError("project_owner_mismatch", 403);
    const project = JSON.parse(projectRow.project_json || "{}");
    const scenes = project.production?.scenes || [];
    const index = scenes.findIndex((scene) => Number(scene.scene) === Number(job.scene_number));
    if (index < 0) return jsonError("scene_checkpoint_missing", 409);
    const stored = await uploadPrivateDriveImage(env, String(job.user_id), String(job.project_id), Number(job.scene_number), bytes);
    const now = new Date().toISOString();
    const digest = await sha256(bytes);
    const sourceCheckpoint = {
      type: "private_google_drive", drive_file_id: stored.drive_file_id,
      drive_file_name: stored.drive_file_name, sha256: digest, mime_type: mime,
      source: "colab_comfyui", received_at: now
    };
    const pendingQc = { status: "pending", source: "colab_comfyui", checked_at: null, visual_review_required: true };
    // json_set updates only this scene's durable path. Concurrent scene callbacks
    // therefore cannot overwrite one another's Drive IDs in a stale project snapshot.
    const scenePath = "$.production.scenes[" + index + "]";
    await env.DB.prepare(
      "UPDATE projects SET status='images_generating', updated_at=?, project_json=json_set(project_json, ?, ?, ?, ?, ?, 'generated_unreviewed', ?, json(?), ?, json(?), '$.images.provider', 'Colab GPU / local ComfyUI', '$.images.status', 'generating', '$.updated_at', ?) WHERE project_id=? AND user_id=?"
    ).bind(
      now,
      scenePath + ".drive_file_id", stored.drive_file_id,
      scenePath + ".drive_file_name", stored.drive_file_name,
      scenePath + ".image_status",
      scenePath + ".source_image_checkpoint", JSON.stringify(sourceCheckpoint),
      scenePath + ".qc", JSON.stringify(pendingQc),
      now, job.project_id, String(job.user_id)
    ).run();
    const saved = await env.DB.prepare(
      "UPDATE comfyui_scene_jobs SET status='completed', drive_file_id=?, drive_file_name=?, output_sha256=?, claim_token=NULL, lease_expires_at=NULL, error=NULL, updated_at=? WHERE job_id=? AND status='claimed' AND claim_token=?"
    ).bind(stored.drive_file_id, stored.drive_file_name, digest, now, jobId, claimToken).run();
    if (!saved?.meta?.changes) return jsonError("claim_changed_during_completion", 409);

    const pending = await env.DB.prepare(
      "SELECT COUNT(*) AS count FROM comfyui_scene_jobs WHERE project_id=? AND status IN ('queued','claimed')"
    ).bind(job.project_id).first();
    if (!testMode && Number(pending?.count || 0) === 0 && env.TELEGRAM_WORKFLOW) {
      const callback = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id=? ORDER BY created_at DESC LIMIT 1").bind(job.project_id).first();
      if (callback?.ref) {
        const userId = String(job.user_id);
        try {
          await env.TELEGRAM_WORKFLOW.create({
            id: "comfyui-ready-" + job.project_id + "-" + Math.floor(Date.now() / 60000),
            params: { update: {
              auto_approved_project: true, auto_image_resume: true,
              callback_query: { from: { id: Number(userId) }, message: { chat: { id: Number(userId) } }, data: "approve:" + callback.ref }
            } }
          });
        } catch (error) {
          if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) throw error;
        }
      }
    }
    return Response.json({ ok: true, status: "generated_unreviewed", drive_file_id: stored.drive_file_id, sha256: digest, mime_type: mime });
  }

  return jsonError("method_not_found", 404);
}
