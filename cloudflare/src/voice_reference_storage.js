import { deriveRenderUploadToken, driveApiFetch } from "./youtube_publishing.js";

const REFERENCE_FILENAME = "UNTRACED_voice_reference_90s.wav";

export async function handleRenderVoiceReferenceDownload(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) {
    return Response.json({ error: "Unauthorized" }, { status: 401 });
  }
  if (request.method !== "GET") return Response.json({ error: "Method not allowed" }, { status: 405 });
  if (!env.DB) return Response.json({ error: "Database unavailable" }, { status: 503 });

  const url = new URL(request.url);
  const projectId = String(url.searchParams.get("project_id") || "");
  const userId = String(url.searchParams.get("user_id") || "");
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d+$/.test(userId)) {
    return Response.json({ error: "Invalid project or user." }, { status: 400 });
  }

  const row = await env.DB.prepare(
    "SELECT user_id, project_json FROM projects WHERE project_id = ?"
  ).bind(projectId).first();
  if (!row || String(row.user_id) !== userId) {
    return Response.json({ error: "Project owner mismatch." }, { status: 403 });
  }
  let project;
  try { project = JSON.parse(row.project_json || "{}"); }
  catch { return Response.json({ error: "Invalid project data." }, { status: 409 }); }
  if (String(project.owner_user_id || "") !== userId) {
    return Response.json({ error: "Project owner mismatch." }, { status: 403 });
  }

  try {
    const folderQuery = "name = 'UNTRACED_PRIVATE_STORAGE' and mimeType = 'application/vnd.google-apps.folder' and trashed = false";
    const folderResponse = await driveApiFetch(
      env, userId,
      "https://www.googleapis.com/drive/v3/files?" + new URLSearchParams({
        q: folderQuery, spaces: "drive", pageSize: "10", fields: "files(id,name)"
      }).toString()
    );
    const folderBody = await folderResponse.json().catch(() => ({}));
    if (!folderResponse.ok) throw new Error("Private Drive folder lookup failed (HTTP " + folderResponse.status + ").");
    const folders = folderBody.files || [];
    if (folders.length === 0) return Response.json({ error: "Voice reference was not found in UNTRACED private Drive." }, { status: 404 });
    if (folders.length !== 1) return Response.json({ error: "Multiple UNTRACED private Drive folders found; refusing ambiguous voice lookup." }, { status: 409 });

    const escapedName = REFERENCE_FILENAME.replace(/\\/g, "\\\\").replace(/'/g, "\\'");
    const fileQuery = "'" + String(folders[0].id) + "' in parents and name = '" + escapedName + "' and trashed = false";
    const fileResponse = await driveApiFetch(
      env, userId,
      "https://www.googleapis.com/drive/v3/files?" + new URLSearchParams({
        q: fileQuery, spaces: "drive", pageSize: "10",
        fields: "files(id,name,size,mimeType,modifiedTime)"
      }).toString()
    );
    const fileBody = await fileResponse.json().catch(() => ({}));
    if (!fileResponse.ok) throw new Error("Private Drive voice-reference lookup failed (HTTP " + fileResponse.status + ").");
    let matches = fileBody.files || [];
    // Older uploads may have been saved in Drive root or another folder.
    // If the canonical private folder does not contain the exact file, search
    // the owner's Drive for that exact filename before reporting it missing.
    if (matches.length === 0) {
      const globalQuery = "name = '" + escapedName + "' and trashed = false";
      const globalResponse = await driveApiFetch(
        env, userId,
        "https://www.googleapis.com/drive/v3/files?" + new URLSearchParams({
          q: globalQuery, spaces: "drive", pageSize: "10",
          fields: "files(id,name,size,mimeType,modifiedTime)"
        }).toString()
      );
      const globalBody = await globalResponse.json().catch(() => ({}));
      if (!globalResponse.ok) throw new Error("Private Drive global voice-reference lookup failed (HTTP " + globalResponse.status + ").");
      matches = globalBody.files || [];
    }
    if (matches.length === 0) return Response.json({ error: "Voice reference " + REFERENCE_FILENAME + " was not found anywhere in the connected Drive." }, { status: 404 });
    if (matches.length !== 1) return Response.json({ error: "Multiple exact voice-reference files found; refusing ambiguous lookup." }, { status: 409 });

    const file = matches[0];
    const size = Number(file.size || 0);
    if (!String(file.mimeType || "").toLowerCase().includes("audio") || size <= 44 || size > 20 * 1024 * 1024) {
      return Response.json({ error: "Private Drive voice reference must be a valid audio file no larger than 20 MB." }, { status: 415 });
    }
    const media = await driveApiFetch(
      env, userId,
      "https://www.googleapis.com/drive/v3/files/" + encodeURIComponent(String(file.id)) + "?alt=media"
    );
    if (!media.ok) throw new Error("Private Drive voice-reference download failed (HTTP " + media.status + ").");
    const bytes = await media.arrayBuffer();
    if (!bytes.byteLength || bytes.byteLength > 20 * 1024 * 1024) {
      throw new Error("Private Drive voice reference is empty or exceeds the 20 MB download limit.");
    }
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    const sha256 = [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
    return new Response(bytes, {
      headers: {
        "content-type": String(file.mimeType || "audio/wav"),
        "content-disposition": 'attachment; filename="' + REFERENCE_FILENAME + '"',
        "cache-control": "no-store",
        "content-length": String(bytes.byteLength),
        "x-content-sha256": sha256,
        "x-drive-file-name": REFERENCE_FILENAME
      }
    });
  } catch (error) {
    console.error("Private Drive voice-reference download failed", error);
    return Response.json({ error: String(error?.message || error).slice(0, 400) }, { status: 502 });
  }
}
