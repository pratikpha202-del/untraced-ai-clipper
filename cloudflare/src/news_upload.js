import { deriveRenderUploadToken, driveApiFetch } from "./youtube_publishing.js";
import { releaseStudioProjectLock } from "./studio_project_lock.js";
import { finishCurrentStudioProjectJob } from "./studio_jobs.js";

export async function handleNewsAssetUpload(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer[ \t]+/i, "");
  if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
  if (request.method !== "POST") return Response.json({ error: "Method not allowed" }, { status: 405 });
  try {
    const form = await request.formData();
    const projectId = String(form.get("project_id") || "");
    const userId = String(form.get("user_id") || "");
    const file = form.get("video");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d{1,20}$/.test(userId) || !file || typeof file.arrayBuffer !== "function") {
      return Response.json({ error: "Invalid News project, owner, or MP4." }, { status: 400 });
    }
    if (Number(file.size || 0) <= 1024 || Number(file.size || 0) > 49 * 1024 * 1024) {
      return Response.json({ error: "News MP4 must be larger than 1 KB and no larger than 49 MB." }, { status: 413 });
    }
    const row = await env.DB.prepare("SELECT user_id, status FROM commentary_projects WHERE project_id = ?").bind(projectId).first();
    if (!row || String(row.user_id) !== userId) return Response.json({ error: "News project not found or owner mismatch." }, { status: 404 });
    if (String(row.status) === "cancel_requested") {
      const stoppedAt = new Date().toISOString();
      await env.DB.prepare("UPDATE commentary_projects SET status = 'cancelled', stage = 'cancelled_at_runner_checkpoint', updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'cancel_requested'")
        .bind(stoppedAt, projectId, userId).run();
      await finishCurrentStudioProjectJob(env.DB, projectId, userId, "cancelled", { errorCode: "project_cancelled" });
      await releaseStudioProjectLock(env.DB, projectId);
      return Response.json({ error: "News render was cancelled at the runner checkpoint. Global Studio lock released." }, { status: 409 });
    }
    if (!["render_queued", "rendering", "failed"].includes(String(row.status))) {
      return Response.json({ error: "News project is not in a renderable state." }, { status: 409 });
    }
    const folderQuery = "name = 'UNTRACED_PRIVATE_STORAGE' and mimeType = 'application/vnd.google-apps.folder' and trashed = false";
    const folderResponse = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files?" + new URLSearchParams({ q: folderQuery, spaces: "drive", fields: "files(id,name)", pageSize: "10" }));
    const folderBody = await folderResponse.json().catch(() => ({}));
    if (!folderResponse.ok) throw new Error("Private Drive folder lookup failed: " + String(folderBody.error?.message || folderResponse.status));
    if ((folderBody.files || []).length > 1) throw new Error("Multiple UNTRACED_PRIVATE_STORAGE folders found; refusing ambiguous upload.");
    let folderId = folderBody.files?.[0]?.id;
    if (!folderId) {
      const created = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files?fields=id,name", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: "UNTRACED_PRIVATE_STORAGE", mimeType: "application/vnd.google-apps.folder" })
      });
      const folder = await created.json().catch(() => ({}));
      if (!created.ok || !folder.id) throw new Error("Private Drive folder creation failed: " + String(folder.error?.message || created.status));
      folderId = String(folder.id);
    }
    const bytes = await file.arrayBuffer();
    const filename = "UNTRACED_NEWS_" + projectId.replace(/[^A-Za-z0-9_-]/g, "_") + "_9x16.mp4";
    const metadata = {
      name: filename, mimeType: "video/mp4", parents: [folderId],
      appProperties: { untraced_project_id: projectId, untraced_asset_type: "news_output", untraced_aspect: "9:16" }
    };
    const init = await driveApiFetch(env, userId, "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,size,mimeType", {
      method: "POST",
      headers: { "content-type": "application/json; charset=UTF-8", "x-upload-content-type": "video/mp4", "x-upload-content-length": String(bytes.byteLength) },
      body: JSON.stringify(metadata)
    });
    if (!init.ok) throw new Error("Private News Drive upload initialization failed: " + (await init.text()).slice(0, 300));
    const uploadUrl = init.headers.get("location");
    if (!uploadUrl || !uploadUrl.startsWith("https://www.googleapis.com/upload/drive/v3/files")) throw new Error("Google Drive returned an invalid News upload URL.");
    const uploaded = await fetch(uploadUrl, { method: "PUT", headers: { "content-type": "video/mp4" }, body: bytes });
    const saved = await uploaded.json().catch(() => ({}));
    if (!uploaded.ok || !saved.id) throw new Error("Private News Drive upload failed: " + String(saved.error?.message || uploaded.status));
    let descriptionResult = null;
    const descriptionFile = form.get("description");
    if (descriptionFile && typeof descriptionFile.arrayBuffer === "function") {
      if (Number(descriptionFile.size || 0) <= 0 || Number(descriptionFile.size || 0) > 256 * 1024) {
        throw new Error("News description must be non-empty and no larger than 256 KB.");
      }
      const descriptionMetadata = {
        name: "UNTRACED_NEWS_" + projectId.replace(/[^A-Za-z0-9_-]/g, "_") + "_DESCRIPTION.txt",
        mimeType: "text/plain", parents: [folderId],
        appProperties: { untraced_project_id: projectId, untraced_asset_type: "news_description" }
      };
      const multipart = new FormData();
      multipart.append("metadata", new Blob([JSON.stringify(descriptionMetadata)], { type: "application/json; charset=UTF-8" }));
      multipart.append("file", new Blob([await descriptionFile.arrayBuffer()], { type: "text/plain" }), descriptionMetadata.name);
      const descriptionUpload = await driveApiFetch(env, userId,
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,size,mimeType",
        { method: "POST", body: multipart });
      descriptionResult = await descriptionUpload.json().catch(() => ({}));
      if (!descriptionUpload.ok || !descriptionResult.id) {
        throw new Error("Private News description upload failed: " + String(descriptionResult.error?.message || descriptionUpload.status));
      }
    }
    const now = new Date().toISOString();
    const transitioned = await env.DB.prepare("UPDATE commentary_projects SET status = 'awaiting_video_approval', progress_percent = 100, stage = 'awaiting_video_approval', last_error = NULL, drive_file_id = ?, drive_file_name = ?, updated_at = ? WHERE project_id = ? AND user_id = ? AND status IN ('render_queued','rendering')")
      .bind(String(saved.id), filename, now, projectId, userId).run();
    if (!Number(transitioned?.meta?.changes || 0)) {
      const latest = await env.DB.prepare("SELECT status FROM commentary_projects WHERE project_id = ? AND user_id = ?").bind(projectId, userId).first();
      if (latest?.status === "cancel_requested") {
        await env.DB.prepare("UPDATE commentary_projects SET status = 'cancelled', stage = 'cancelled_at_upload_checkpoint', updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'cancel_requested'")
          .bind(new Date().toISOString(), projectId, userId).run();
        await finishCurrentStudioProjectJob(env.DB, projectId, userId, "cancelled", { errorCode: "project_cancelled", drive_file_id: String(saved.id) });
        await releaseStudioProjectLock(env.DB, projectId);
        return Response.json({ error: "News render cancelled at upload checkpoint. Existing Drive file is preserved; Global Studio lock released." }, { status: 409 });
      }
      return Response.json({ error: "News project state changed before final-video approval could be created." }, { status: 409 });
    }
    await finishCurrentStudioProjectJob(env.DB, projectId, userId, "succeeded", {
      drive_file_id: String(saved.id), drive_file_name: filename, description_file_id: descriptionResult?.id || null
    });
    return Response.json({ ok: true, project_id: projectId, drive_file_id: String(saved.id), drive_file_name: filename, description_file_id: descriptionResult?.id || null, description_file_name: descriptionResult?.name || null, size_bytes: Number(saved.size || file.size), visibility: "private" });
  } catch (error) {
    console.error("Private News Drive upload failed", error);
    return Response.json({ error: String(error?.message || error).slice(0, 500) }, { status: 500 });
  }
}

export async function handleNewsRenderStatus(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
  try {
    const body = await request.json();
    const projectId = String(body.project_id || "");
    const userId = String(body.user_id || "");
    const message = String(body.error || "News CPU render failed.").slice(0, 500);
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d{1,20}$/.test(userId)) {
      return Response.json({ error: "Invalid News project or owner." }, { status: 400 });
    }
    const current = await env.DB.prepare("SELECT status FROM commentary_projects WHERE project_id = ? AND user_id = ? AND mode = 'news'").bind(projectId, userId).first();
    if (current?.status === "cancel_requested") {
      const stoppedAt = new Date().toISOString();
      const result = await env.DB.prepare(
        "UPDATE commentary_projects SET status = 'cancelled', stage = 'cancelled_after_runner_failure', last_error = NULL, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'cancel_requested'"
      ).bind(stoppedAt, projectId, userId).run();
      if (Number(result?.meta?.changes || 0)) {
        await finishCurrentStudioProjectJob(env.DB, projectId, userId, "cancelled", { errorCode: "project_cancelled" });
        await releaseStudioProjectLock(env.DB, projectId);
      }
      return Response.json({ ok: true, cancelled: true, lock_released: Number(result?.meta?.changes || 0) > 0 });
    }
    const result = await env.DB.prepare(
      "UPDATE commentary_projects SET status = 'failed', progress_percent = 12, stage = 'news_render_failed', last_error = ?, updated_at = ? WHERE project_id = ? AND user_id = ? AND mode = 'news' AND status IN ('render_queued','rendering')"
    ).bind(message, new Date().toISOString(), projectId, userId).run();
    if (Number(result?.meta?.changes || 0)) {
      await finishCurrentStudioProjectJob(env.DB, projectId, userId, "failed", { errorCode: "news_render_failed", error: message });
    }
    return Response.json({ ok: true, updated: Number(result?.meta?.changes || 0) });
  } catch (error) {
    console.error("News render status callback failed", error);
    return Response.json({ error: String(error?.message || error).slice(0, 400) }, { status: 500 });
  }
}
