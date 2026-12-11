import { deriveRenderUploadToken } from "./youtube_publishing.js";

export async function handleCharacterAssetGenerationRequest(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }
  if (request.method !== "POST") return Response.json({ error: "method_not_allowed" }, { status: 405 });
  if (!env.DB || !env.IMAGE_WORKER?.fetch) {
    return Response.json({ error: "character_asset_generation_unavailable" }, { status: 503 });
  }
  const contentLength = Number(request.headers.get("content-length") || 0);
  if (contentLength > 2_500_000) return Response.json({ error: "request_too_large" }, { status: 413 });
  let body;
  try { body = await request.json(); }
  catch { return Response.json({ error: "invalid_json" }, { status: 400 }); }

  const projectId = String(body?.project_id || "");
  const userId = String(body?.user_id || "");
  const prompt = String(body?.prompt || "").trim();
  const reference = body?.reference_image_base64;
  const referenceMime = String(body?.reference_mime_type || "");
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\d{0,19}$/.test(userId)) {
    return Response.json({ error: "invalid_project_or_user" }, { status: 400 });
  }
  if (!prompt || prompt.length > 2048) return Response.json({ error: "invalid_prompt" }, { status: 400 });
  if (reference !== undefined && (typeof reference !== "string" || reference.length > 2_000_000 || referenceMime !== "image/png")) {
    return Response.json({ error: "invalid_reference_image" }, { status: 400 });
  }

  const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?")
    .bind(projectId).first();
  if (!row || String(row.user_id) !== userId) {
    return Response.json({ error: "project_owner_mismatch" }, { status: 403 });
  }
  let project;
  try { project = JSON.parse(row.project_json || "{}"); }
  catch { return Response.json({ error: "invalid_project_data" }, { status: 409 }); }
  const approvedScenes = project.production?.scenes || [];
  if (project.script?.status !== "approved") {
    return Response.json({ error: "project_script_not_approved" }, { status: 409 });
  }
  // The first image-only call in a character pack creates its canonical reference.
  // It must be allowed before scene keyframes exist; every subsequent call carries
  // that reference and creates a rig part after structural scene checkpoints exist.
  const isCanonicalReference = reference === undefined;
  const sceneImagesApproved = Array.isArray(approvedScenes) && approvedScenes.length > 0
    && ["passed", "deferred"].includes(project.images?.qc?.status)
    && approvedScenes.every((scene) => scene.drive_file_id && ["passed", "deferred"].includes(scene.qc?.status));
  if (!isCanonicalReference && !sceneImagesApproved) {
    return Response.json({ error: "project_scene_images_not_fully_qc_approved_in_private_drive" }, { status: 409 });
  }

  const route = reference === undefined ? "/generate" : "/generate-reference";
  const payload = reference === undefined ? { prompt } : {
    prompt, reference_image_base64: reference, reference_mime_type: referenceMime
  };
  try {
    const response = await env.IMAGE_WORKER.fetch("https://image-worker" + route, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload)
    });
    const result = await response.json().catch(() => ({ error: "invalid_image_worker_response" }));
    if (!response.ok) {
      return Response.json(result, { status: response.status, headers: { "cache-control": "no-store" } });
    }
    if (typeof result.image !== "string" || !result.image) {
      return Response.json({ error: "invalid_image_worker_result" }, { status: 502 });
    }
    return Response.json({ image: result.image, provider: reference === undefined ? "flux-1-schnell" : "flux-2-klein-4b" }, {
      headers: { "cache-control": "no-store" }
    });
  } catch (error) {
    console.error("Character asset generation service binding failed", String(error?.message || error).slice(0, 250));
    return Response.json({ error: "image_worker_unavailable" }, { status: 503 });
  }
}
