import { deriveRenderUploadToken } from "./youtube_publishing.js";
import { REQUIRED_CHARACTER_RIG_PARTS } from "./character_asset_storage.js";

const noStore = { "cache-control": "no-store" };

function clean(value, limit = 500) {
  return String(value || "").replace(/[\r\n]+/g, " ").trim().slice(0, limit);
}

function identitySummary(character, bible) {
  return [
    "Character name: " + clean(character.display_name || character.name || character.character_id, 100),
    "Age/role: " + clean([character.age_range, character.role].filter(Boolean).join("; "), 160),
    "Face and hair: " + clean(character.face_and_hair, 300),
    "Body and posture: " + clean(character.body_and_posture, 250),
    "Fixed costume: " + clean(character.fixed_costume, 250),
    "Distinctive details: " + clean(character.distinctive_details, 200),
    "Story visual style: " + clean(bible.visual_style, 200),
    "Global constraints: " + clean(bible.global_negative_prompt, 200)
  ].filter((line) => !line.endsWith(": ")).join("\n");
}

export async function handleCharacterRigVisualQcRequest(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) {
    return Response.json({ error: "unauthorized" }, { status: 401, headers: noStore });
  }
  if (request.method !== "POST") return Response.json({ error: "method_not_allowed" }, { status: 405, headers: noStore });
  if (!env.DB || !env.IMAGE_WORKER?.fetch) {
    return Response.json({ error: "character_visual_qc_unavailable" }, { status: 503, headers: noStore });
  }
  const contentLength = Number(request.headers.get("content-length") || 0);
  if (contentLength > 2_500_000) return Response.json({ error: "request_too_large" }, { status: 413, headers: noStore });
  let body;
  try { body = await request.json(); }
  catch { return Response.json({ error: "invalid_json" }, { status: 400, headers: noStore }); }

  const projectId = String(body?.project_id || "");
  const userId = String(body?.user_id || "");
  const characterId = String(body?.character_id || "");
  const contactSheet = body?.contact_sheet_base64;
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\d{0,19}$/.test(userId)
      || !/^[A-Za-z0-9_-]{1,64}$/.test(characterId)) {
    return Response.json({ error: "invalid_project_owner_or_character" }, { status: 400, headers: noStore });
  }
  if (typeof contactSheet !== "string" || contactSheet.length < 100 || contactSheet.length > 2_000_000
      || body?.mime_type !== "image/jpeg") {
    return Response.json({ error: "invalid_character_qc_contact_sheet" }, { status: 400, headers: noStore });
  }

  const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?")
    .bind(projectId).first();
  if (!row || String(row.user_id) !== userId) {
    return Response.json({ error: "project_owner_mismatch" }, { status: 403, headers: noStore });
  }
  let project;
  try { project = JSON.parse(row.project_json || "{}"); }
  catch { return Response.json({ error: "invalid_project_data" }, { status: 409, headers: noStore }); }
  const scenes = project.production?.scenes || [];
  if (String(project.owner_user_id || "") !== userId || project.script?.status !== "approved"
      || !scenes.length || project.images?.qc?.status !== "passed"
      || scenes.some((scene) => !scene.drive_file_id || scene.qc?.status !== "passed")) {
    return Response.json({ error: "project_scene_images_not_fully_qc_approved_in_private_drive" }, { status: 409, headers: noStore });
  }
  const bible = project.production?.character_bible;
  const character = bible?.characters?.find((item) => String(item.character_id || item.id || "") === characterId);
  if (!character) return Response.json({ error: "character_not_in_approved_character_bible" }, { status: 404, headers: noStore });

  const pack = project.production?.character_assets?.[characterId];
  if (!pack?.reference?.drive_file_id
      || REQUIRED_CHARACTER_RIG_PARTS.some((part) => !pack.rig_parts?.[part]?.drive_file_id)) {
    return Response.json({ error: "character_asset_checkpoints_incomplete_before_visual_qc" }, { status: 409, headers: noStore });
  }

  try {
    const response = await env.IMAGE_WORKER.fetch("https://image-worker/inspect-character-rig", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        contact_sheet_base64: contactSheet,
        mime_type: "image/jpeg",
        character_name: clean(character.display_name || character.name || characterId, 100),
        identity_summary: identitySummary(character, bible)
      })
    });
    const result = await response.json().catch(() => ({ error: "invalid_image_worker_qc_response" }));
    if (!response.ok) {
      return Response.json(result, { status: response.status, headers: noStore });
    }
    if (typeof result.answer !== "string" || !result.answer) {
      return Response.json({ error: "invalid_character_visual_qc_result" }, { status: 502, headers: noStore });
    }
    return Response.json({
      answer: result.answer,
      model: result.model || "@cf/moondream/moondream3.1-9B-A2B",
      provider: result.provider || "Cloudflare Workers AI Moondream 3.1"
    }, { headers: noStore });
  } catch (error) {
    console.error("Private character visual QC service binding failed", String(error?.message || error).slice(0, 250));
    return Response.json({ error: "character_visual_qc_worker_unavailable" }, { status: 503, headers: noStore });
  }
}
