import { createScriptVersion, saveDepartmentCheckpoint } from "./department_checkpoints.js";
import { deriveRenderUploadToken } from "./youtube_publishing.js";

const noStore = { "cache-control": "no-store" };

async function authorized(request, env) {
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\\s+/i, "");
  if (!supplied) return false;
  const expected = await deriveRenderUploadToken(env);
  return Boolean(expected && supplied.length === expected.length && supplied === expected);
}

export async function handleAnimationCheckpoint(request, env) {
  if (request.method !== "POST") return Response.json({ error: "method_not_allowed" }, { status: 405, headers: noStore });
  if (!await authorized(request, env)) return Response.json({ error: "unauthorized" }, { status: 401, headers: noStore });
  if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503, headers: noStore });
  let body;
  try { body = await request.json(); } catch { return Response.json({ error: "invalid_json" }, { status: 400, headers: noStore }); }
  const projectId = String(body?.project_id || "");
  const userId = String(body?.user_id || "");
  const scriptVersion = String(body?.script_version || "");
  const animationProject = body?.animation_project;
  const animationDriveAssets = body?.animation_drive_assets ?? {};
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\\d{0,19}$/.test(userId)
      || !/^[a-f0-9]{64}$/.test(scriptVersion) || !animationProject || typeof animationProject !== "object"
      || !Array.isArray(animationProject.scenes) || !animationProject.scenes.length
      || !animationDriveAssets || typeof animationDriveAssets !== "object" || Array.isArray(animationDriveAssets)) {
    return Response.json({ error: "invalid_animation_checkpoint" }, { status: 400, headers: noStore });
  }
  const encoded = JSON.stringify({ animation_project: animationProject, animation_drive_assets: animationDriveAssets });
  if (encoded.length > 450000) return Response.json({ error: "animation_checkpoint_too_large" }, { status: 413, headers: noStore });
  const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
  if (!row || String(row.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403, headers: noStore });
  let project;
  try { project = JSON.parse(row.project_json || "{}"); } catch { return Response.json({ error: "invalid_project_data" }, { status: 409, headers: noStore }); }
  if (String(project.owner_user_id || "") !== userId || project.script?.status !== "approved") {
    return Response.json({ error: "project_not_approved" }, { status: 409, headers: noStore });
  }
  const approvedScript = String(project.files?.["scripts/narration.txt"] || project.script?.script || project.script?.content || "");
  if (!approvedScript.trim() || await createScriptVersion(approvedScript) !== scriptVersion) {
    return Response.json({ error: "script_version_mismatch" }, { status: 409, headers: noStore });
  }
  const checkpoint = await saveDepartmentCheckpoint(env.DB, {
    projectId, scriptVersion, department: "animation", taskKey: "owned-animation-manifest",
    status: "ready",
    payload: { animation_project: animationProject, animation_drive_assets: animationDriveAssets, scene_count: animationProject.scenes.length }
  });
  return Response.json({ ok: true, status: "ready", scene_count: animationProject.scenes.length, updated_at: checkpoint.updatedAt }, { headers: noStore });
}
