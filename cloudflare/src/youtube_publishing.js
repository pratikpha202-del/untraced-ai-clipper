import { finishCurrentStudioProjectJob } from "./studio_jobs.js";
const GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth";
const GOOGLE_TOKEN = "https://oauth2.googleapis.com/token";
const YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload";
const DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file";
const DRIVE_READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly";
const YOUTUBE_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos";

function base64(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}
function unbase64(value) {
  const binary = atob(value);
  return Uint8Array.from(binary, (char) => char.charCodeAt(0));
}
async function sha256(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}
async function encryptionKey(env) {
  const encoded = String(env.YOUTUBE_PUBLISH_TOKEN_ENCRYPTION_KEY || "");
  const source = encoded || String(env.GOOGLE_OAUTH_CLIENT_SECRET || "");
  if (!source) throw new Error("A stable YouTube token encryption key or Google OAuth client secret is required.");
  // Derive a stable, app-specific AES key from an existing Worker secret.
  const raw = encoded ? unbase64(encoded) : new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode("UNTRACED_YOUTUBE_TOKEN_V1:" + source)));
  if (raw.length !== 32) throw new Error("YouTube publishing token encryption key must be base64-encoded 32 bytes.");
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
}
export async function encryptYoutubeToken(env, token) {
  const key = await encryptionKey(env);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const plaintext = new TextEncoder().encode(JSON.stringify(token));
  const ciphertext = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await key, plaintext);
  return base64(new Uint8Array([...iv, ...new Uint8Array(ciphertext)]));
}
export async function decryptYoutubeToken(env, ciphertext) {
  const key = await encryptionKey(env);
  const packed = unbase64(ciphertext);
  if (packed.length <= 12) throw new Error("Stored YouTube publishing credential is invalid.");
  const plaintext = await crypto.subtle.decrypt({ name: "AES-GCM", iv: packed.slice(0, 12) }, await key, packed.slice(12));
  return JSON.parse(new TextDecoder().decode(plaintext));
}
function oauthConfig(env) {
  const config = {
    client_id: String(env.GOOGLE_OAUTH_CLIENT_ID || ""),
    client_secret: String(env.GOOGLE_OAUTH_CLIENT_SECRET || ""),
    redirect_uri: String(env.YOUTUBE_OAUTH_REDIRECT_URI || "")
  };
  if (!config.client_id || !config.client_secret || !config.redirect_uri) {
    throw new Error("YouTube publishing OAuth is not configured. Set the Google OAuth client and publishing callback URL.");
  }
  return config;
}
export async function createYoutubePublishAuthorizationUrl(env, userId) {
  const config = oauthConfig(env);
  if (!/^\d+$/.test(String(userId))) throw new Error("Invalid Telegram user.");
  const state = base64(crypto.getRandomValues(new Uint8Array(32))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  const now = new Date();
  await env.DB.prepare("INSERT INTO youtube_publish_oauth_states (state_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)")
    .bind(await sha256(state), String(userId), now.toISOString(), new Date(now.getTime() + 10 * 60 * 1000).toISOString()).run();
  const url = new URL(GOOGLE_AUTHORIZE);
  url.search = new URLSearchParams({
    client_id: config.client_id, redirect_uri: config.redirect_uri,
    response_type: "code", scope: YOUTUBE_UPLOAD_SCOPE,
    access_type: "offline", prompt: "consent", include_granted_scopes: "false", state
  }).toString();
  return url.toString();
}
export async function createGoogleDriveAuthorizationUrl(env, userId) {
  const config = oauthConfig(env);
  if (!/^\d+$/.test(String(userId))) throw new Error("Invalid Telegram user.");
  const state = base64(crypto.getRandomValues(new Uint8Array(32))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  const now = new Date();
  await env.DB.prepare("INSERT INTO google_drive_oauth_states (state_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)").bind(await sha256(state), String(userId), now.toISOString(), new Date(now.getTime() + 10 * 60 * 1000).toISOString()).run();
  const url = new URL(GOOGLE_AUTHORIZE);
  url.search = new URLSearchParams({ client_id: config.client_id, redirect_uri: config.redirect_uri, response_type: "code", scope: DRIVE_FILE_SCOPE + " " + DRIVE_READONLY_SCOPE, access_type: "offline", prompt: "consent", include_granted_scopes: "false", state }).toString();
  return url.toString();
}
export async function getPrivateDriveAccessToken(env, userId) {
  if (!/^\\d{1,20}$/.test(String(userId || ""))) throw new Error("Invalid Telegram user ID.");
  return getDriveAccessToken(env, userId);
}

async function getDriveAccessToken(env, userId, { forceRefresh = false } = {}) {
  const row = await env.DB.prepare("SELECT ciphertext FROM google_drive_tokens WHERE user_id = ?").bind(String(userId)).first();
  if (!row?.ciphertext) throw new Error("Connect private Google Drive first with /connectdrive.");
  const token = await decryptYoutubeToken(env, row.ciphertext);
  if (!forceRefresh && token.access_token && Number(token.expires_at) > Date.now() + 60000) return token.access_token;
  if (!token.refresh_token) throw new Error("Private Google Drive authorization is incomplete. Reconnect with /connectdrive.");
  const config = oauthConfig(env);
  const response = await fetch(GOOGLE_TOKEN, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      client_id: config.client_id, client_secret: config.client_secret,
      refresh_token: token.refresh_token, grant_type: "refresh_token"
    })
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok || !payload.access_token) {
    const detail = String(payload.error_description || payload.error || "Google Drive token refresh failed.");
    if (payload.error === "invalid_grant" || /expired or revoked|invalid_grant/i.test(detail)) {
      throw new Error("Private Google Drive refresh authorization is expired or revoked. Reconnect with /connectdrive; automatic refresh cannot restore a revoked Google grant.");
    }
    throw new Error(detail + " Reconnect with /connectdrive if the problem continues.");
  }
  token.access_token = payload.access_token;
  token.expires_at = Date.now() + Number(payload.expires_in || 3600) * 1000;
  const ciphertext = await encryptYoutubeToken(env, token);
  await env.DB.prepare("UPDATE google_drive_tokens SET ciphertext = ?, updated_at = ? WHERE user_id = ?")
    .bind(ciphertext, new Date().toISOString(), String(userId)).run();
  return token.access_token;
}

// Retry one authenticated Drive API request if a token is rejected before its
// locally stored expiry. The request body is replayed at most once.
export async function driveApiFetch(env, userId, url, init = {}) {
  const send = async (accessToken) => {
    const headers = new Headers(init.headers || {});
    headers.set("authorization", "Bearer " + accessToken);
    return fetch(url, { ...init, headers });
  };
  const accessToken = await getDriveAccessToken(env, userId);
  const response = await send(accessToken);
  if (response.status !== 401) return response;
  return send(await getDriveAccessToken(env, userId, { forceRefresh: true }));
}

export function isTemporaryProjectDriveAsset(file, projectId) {
  const properties = file?.appProperties || {};
  if (String(properties.untraced_project_id || "") !== String(projectId || "")) return false;
  if (["reference", "reference_preview", "rig_part", "manifest"].includes(String(properties.untraced_asset_type || ""))) return false;
  return properties.untraced_asset_type === "scene_image" ||
    properties.untraced_asset_type === "reel_output" ||
    properties.untraced_temporary === "true";
}

export async function deletePrivateDriveProjectTemporaryAssets(env, userId, projectId) {
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(String(projectId || ""))) throw new Error("Project ID is invalid for private Drive cleanup.");
  const rootFolderId = await findOrCreatePrivateFolder(env, userId);
  const characterFolderId = await findOrCreatePrivateChildFolder(env, userId, rootFolderId, "CHAR_PRATIK");
  const folderIds = [...new Set([rootFolderId, characterFolderId])];
  let deleted = 0;
  let preserved = 0;
  for (const folderId of folderIds) {
    const query = "'" + folderId + "' in parents and trashed = false and appProperties has { key='untraced_project_id' and value='" + projectId + "' }";
    let pageToken = "";
    do {
      const params = new URLSearchParams({ q: query, spaces: "drive", pageSize: "1000", fields: "nextPageToken,files(id,name,appProperties)" });
      if (pageToken) params.set("pageToken", pageToken);
      const response = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files?" + params.toString());
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error("Private Drive cleanup lookup failed: " + String(body.error?.message || response.status));
      for (const file of body.files || []) {
        if (!isTemporaryProjectDriveAsset(file, projectId)) { preserved += 1; continue; }
        const remove = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files/" + encodeURIComponent(String(file.id)), { method: "DELETE" });
        if (!remove.ok && remove.status !== 404) throw new Error("Could not delete temporary Drive asset " + String(file.name || file.id) + " (HTTP " + remove.status + ").");
        deleted += 1;
      }
      pageToken = String(body.nextPageToken || "");
    } while (pageToken);
  }
  return { deleted, preserved };
}

export async function uploadPrivateDriveImage(env, userId, projectId, sceneNumber, imageBytes) {
  if (!(imageBytes instanceof Uint8Array) || !imageBytes.byteLength) throw new Error("Scene image bytes are empty.");
  if (imageBytes.byteLength > 15 * 1024 * 1024) throw new Error("Scene image exceeds the 15 MB private Drive limit.");
  const folderId = await findOrCreatePrivateFolder(env, userId);
  const safeProject = String(projectId).replace(/[^A-Za-z0-9_-]/g, "_");
  const filename = "UNTRACED_" + safeProject + "_scene_" + String(sceneNumber).padStart(3, "0") + ".jpg";
  const digestBytes = await crypto.subtle.digest("SHA-256", imageBytes);
  const digest = [...new Uint8Array(digestBytes)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  const properties = {
    untraced_project_id: String(projectId),
    untraced_scene: String(sceneNumber),
    untraced_asset_type: "scene_image",
    untraced_sha256: digest
  };
  const escapeQuery = (value) => String(value).replace(/\\/g, "\\\\").replace(/'/g, "\\\\'");
  const query = ["'" + folderId + "' in parents", "trashed = false",
    ...Object.entries(properties).map(([key, value]) =>
      "appProperties has { key='" + escapeQuery(key) + "' and value='" + escapeQuery(value) + "' }"
    )].join(" and ");
  const lookup = await driveApiFetch(env, userId,
    "https://www.googleapis.com/drive/v3/files?q=" + encodeURIComponent(query) +
    "&pageSize=10&fields=files(id,name,size,mimeType,appProperties)"
  );
  const found = await lookup.json().catch(() => ({}));
  if (!lookup.ok) throw new Error("Private Drive scene checkpoint lookup failed: " + String(found.error?.message || lookup.status));
  if ((found.files || []).length > 1) throw new Error("Private Drive has duplicate matching scene checkpoints; refusing ambiguous reuse.");
  if ((found.files || []).length === 1) {
    const saved = found.files[0];
    return {
      drive_file_id: String(saved.id), drive_file_name: String(saved.name || filename),
      size_bytes: Number(saved.size || imageBytes.byteLength), visibility: "private", reused_existing: true,
      sha256: digest
    };
  }
  const metadata = { name: filename, mimeType: "image/jpeg", parents: [folderId], appProperties: properties };
  const init = await driveApiFetch(env, userId, "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,size,mimeType", {
    method: "POST",
    headers: { "content-type": "application/json; charset=UTF-8", "x-upload-content-type": "image/jpeg", "x-upload-content-length": String(imageBytes.byteLength) },
    body: JSON.stringify(metadata)
  });
  if (!init.ok) throw new Error("Private Drive image upload initialization failed: " + (await init.text()).slice(0, 250));
  const uploadUrl = init.headers.get("location");
  if (!uploadUrl || !uploadUrl.startsWith("https://www.googleapis.com/upload/drive/v3/files")) throw new Error("Google Drive returned an invalid image upload URL.");
  const uploaded = await fetch(uploadUrl, { method: "PUT", headers: { "content-type": "image/jpeg" }, body: imageBytes });
  const saved = await uploaded.json().catch(() => ({}));
  if (!uploaded.ok || !saved.id) throw new Error("Private Drive image upload failed: " + String(saved.error?.message || uploaded.status));
  return { drive_file_id: String(saved.id), drive_file_name: filename, size_bytes: Number(saved.size || imageBytes.byteLength), visibility: "private", sha256: digest };
}

async function findOrCreatePrivateChildFolder(env, userId, parentId, childName) {
  const escaped = String(childName).replace(/\\/g, "\\\\").replace(/'/g, "\\\\'");
  const query = "'" + parentId + "' in parents and name = '" + escaped +
    "' and mimeType = 'application/vnd.google-apps.folder' and trashed = false";
  const response = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files?" +
    new URLSearchParams({ q: query, spaces: "drive", fields: "files(id,name)", pageSize: "10" }));
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error("Private Drive character folder lookup failed: " + String(body.error?.message || response.status));
  if ((body.files || []).length > 1) throw new Error("Duplicate private Drive character folders found; refusing ambiguous storage.");
  if (body.files?.length === 1) return String(body.files[0].id);
  const created = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files?fields=id,name", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ name: childName, mimeType: "application/vnd.google-apps.folder", parents: [parentId] })
  });
  const folder = await created.json().catch(() => ({}));
  if (!created.ok || !folder.id) throw new Error("Private Drive character folder creation failed: " + String(folder.error?.message || created.status));
  return String(folder.id);
}

export async function uploadPrivateDriveVoiceReference(env, userId, bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength <= 44 || bytes.byteLength > 20 * 1024 * 1024) {
    throw new Error("Voice reference WAV must be larger than a WAV header and no larger than 20 MB.");
  }
  if (String.fromCharCode(...bytes.slice(0, 4)) !== "RIFF" ||
      String.fromCharCode(...bytes.slice(8, 12)) !== "WAVE") {
    throw new Error("Please send a WAV audio file (PCM WAV), not an OGG voice note or MP3.");
  }
  const folderId = await findOrCreatePrivateFolder(env, userId);
  const filename = "UNTRACED_voice_reference_90s.wav";
  const digestBytes = await crypto.subtle.digest("SHA-256", bytes);
  const digest = [...new Uint8Array(digestBytes)].map((value) => value.toString(16).padStart(2, "0")).join("");
  const query = "'" + folderId + "' in parents and name = '" + filename + "' and trashed = false";
  const lookup = await driveApiFetch(env, userId,
    "https://www.googleapis.com/drive/v3/files?" + new URLSearchParams({ q: query, spaces: "drive", pageSize: "10", fields: "files(id,name,size,mimeType)" }).toString()
  );
  const found = await lookup.json().catch(() => ({}));
  if (!lookup.ok) throw new Error("Private Drive voice-reference lookup failed: " + String(found.error?.message || lookup.status));
  const matches = found.files || [];
  if (matches.length > 1) throw new Error("Multiple voice-reference WAV files exist in private Drive; refusing ambiguous replacement.");
  let saved;
  if (matches.length === 1) {
    const update = await driveApiFetch(env, userId,
      "https://www.googleapis.com/upload/drive/v3/files/" + encodeURIComponent(String(matches[0].id)) + "?uploadType=media&fields=id,name,size,mimeType",
      { method: "PATCH", headers: { "content-type": "audio/wav" }, body: bytes }
    );
    saved = await update.json().catch(() => ({}));
    if (!update.ok || !saved.id) throw new Error("Private Drive voice-reference replacement failed: " + String(saved.error?.message || update.status));
  } else {
    const metadata = { name: filename, mimeType: "audio/wav", parents: [folderId], appProperties: { untraced_asset_type: "owner_voice_reference", untraced_sha256: digest } };
    const multipart = new FormData();
    multipart.append("metadata", new Blob([JSON.stringify(metadata)], { type: "application/json" }));
    multipart.append("file", new Blob([bytes], { type: "audio/wav" }), filename);
    const upload = await driveApiFetch(env, userId,
      "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,size,mimeType",
      { method: "POST", body: multipart }
    );
    saved = await upload.json().catch(() => ({}));
    if (!upload.ok || !saved.id) throw new Error("Private Drive voice-reference upload failed: " + String(saved.error?.message || upload.status));
  }
  const verify = await driveApiFetch(env, userId,
    "https://www.googleapis.com/drive/v3/files/" + encodeURIComponent(String(saved.id)) + "?fields=id,name,size,mimeType"
  );
  const checked = await verify.json().catch(() => ({}));
  if (!verify.ok || !checked.id || checked.name !== filename || Number(checked.size || 0) !== bytes.byteLength) {
    throw new Error("Private Drive voice reference upload could not be verified.");
  }
  return { drive_file_id: String(checked.id), drive_file_name: filename, size_bytes: Number(checked.size), sha256: digest, visibility: "private" };
}

export async function uploadPrivateDriveCharacterAsset(env, userId, projectId, characterId, assetType, assetName, bytes, mimeType) {
  if (!(bytes instanceof Uint8Array) || !bytes.byteLength || bytes.byteLength > 15 * 1024 * 1024) {
    throw new Error("Character asset must be a non-empty file no larger than 15 MB.");
  }
  if (!["reference", "reference_preview", "rig_part", "manifest"].includes(assetType)) throw new Error("Unsupported character asset type.");
  const folderId = await findOrCreatePrivateFolder(env, userId);
  const safe = (value) => String(value).replace(/[^A-Za-z0-9_-]/g, "_");
  const extension = assetType === "manifest" ? ".json" : (mimeType === "image/jpeg" ? ".jpg" : mimeType === "image/webp" ? ".webp" : ".png");
  const filename = "UNTRACED_" + safe(projectId) + "_" + safe(characterId) + "_" +
    safe(assetType) + (assetType === "rig_part" ? "_" + safe(assetName) : "") + extension;
  const properties = {
    untraced_project_id: String(projectId),
    untraced_character_id: String(characterId),
    untraced_asset_type: String(assetType),
    untraced_asset_name: String(assetName || assetType),
    untraced_sha256: await (async () => {
      const digest = await crypto.subtle.digest("SHA-256", bytes);
      return [...new Uint8Array(digest)].map((value) => value.toString(16).padStart(2, "0")).join("");
    })(),
  };
  const escapeQuery = (value) => String(value).replace(/\\/g, "\\\\").replace(/'/g, "\\\\'");
  const query = ["'" + folderId + "' in parents", "trashed = false",
    ...Object.entries(properties).map(([key, value]) =>
      "appProperties has { key='" + escapeQuery(key) + "' and value='" + escapeQuery(value) + "' }"
    )].join(" and ");
  const existingResponse = await driveApiFetch(env, userId,
    "https://www.googleapis.com/drive/v3/files?q=" + encodeURIComponent(query) +
    "&pageSize=10&fields=files(id,name,size,mimeType,appProperties)"
  );
  const existingBody = await existingResponse.json().catch(() => ({}));
  if (!existingResponse.ok) throw new Error("Private Drive asset checkpoint lookup failed: " + String(existingBody.error?.message || existingResponse.status));
  const existing = existingBody.files || [];
  if (existing.length > 1) throw new Error("Private Drive contains duplicate character asset checkpoints; refusing an ambiguous reuse.");
  if (existing.length === 1) {
    const match = existing[0];
    if (match.appProperties?.untraced_sha256 !== properties.untraced_sha256) {
      throw new Error("Private Drive already contains a different version of this character asset; refusing to overwrite or duplicate it.");
    }
    return {
      drive_file_id: String(match.id), drive_file_name: String(match.name || filename),
      size_bytes: Number(match.size || bytes.byteLength), mime_type: match.mimeType || mimeType,
      visibility: "private", reused_existing: true
    };
  }
  const metadata = {
    name: filename, mimeType, parents: [folderId], appProperties: properties
  };
  const init = await driveApiFetch(env, userId, "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,size,mimeType", {
    method: "POST",
    headers: {
      "content-type": "application/json; charset=UTF-8",
      "x-upload-content-type": mimeType,
      "x-upload-content-length": String(bytes.byteLength)
    },
    body: JSON.stringify(metadata)
  });
  if (!init.ok) throw new Error("Private Drive character asset upload initialization failed: " + (await init.text()).slice(0, 250));
  const uploadUrl = init.headers.get("location");
  if (!uploadUrl || !uploadUrl.startsWith("https://www.googleapis.com/upload/drive/v3/files")) {
    throw new Error("Google Drive returned an invalid character asset upload URL.");
  }
  const uploaded = await fetch(uploadUrl, { method: "PUT", headers: { "content-type": mimeType }, body: bytes });
  const saved = await uploaded.json().catch(() => ({}));
  if (!uploaded.ok || !saved.id) throw new Error("Private Drive character asset upload failed: " + String(saved.error?.message || uploaded.status));
  return {
    drive_file_id: String(saved.id), drive_file_name: filename,
    size_bytes: Number(saved.size || bytes.byteLength), mime_type: mimeType,
    visibility: "private"
  };
}


const DEFAULT_MASTER_ASSET_FOLDER_ID = "1_JKA9aEvuON20yb0WVH3-OimS1nL3xP_";
export function isProductionApprovedLibraryImage(file) {
  if (!String(file?.mimeType || "").startsWith("image/")) return false;
  const props = file?.appProperties || {};
  const description = String(file?.description || "");
  const review = String(props.untraced_license_review || props.license_review || props.license_status || "").toUpperCase();
  const license = String(props.untraced_license_id || props.license_id || props.license || description).toUpperCase();
  const explicitlyApproved = ["APPROVED", "LICENSE_APPROVED", "PRODUCTION_APPROVED", "PASS"].includes(review)
    || String(props.untraced_asset_approved || "").toLowerCase() === "true";
  const permittedLicense = /CC0|PUBLIC[ _-]?DOMAIN|\bCC[ _-]?BY(?:[ _-]?SA)?\b/.test(license)
    && !/\bNC\b|NON.?COMMERCIAL|\bND\b|NO.?DERIVATIVES/.test(license);
  return explicitlyApproved && permittedLicense && Number(file.size || 0) <= 6 * 1024 * 1024;
}
export function isReferenceEligibleLibraryImage(file) {
  if (!String(file?.mimeType || "").match(/^image\/(png|jpeg|webp)$/i)) return false;
  const size = Number(file?.size || 0);
  return size > 0 && size <= 6 * 1024 * 1024;
}
function libraryAssetRecord(file) {
  const props = file?.appProperties || {};
  return {
    id: String(file.id), name: String(file.name || ""), mime_type: String(file.mimeType),
    size: Number(file.size || 0), description: String(file.description || ""),
    tags: String(props.untraced_tags || props.tags || ""),
    category: String(props.untraced_category || props.category || ""),
    license: String(props.untraced_license_id || props.license_id || props.license || "not_recorded"),
    license_review: String(props.untraced_license_review || props.license_review || props.license_status || "not_reviewed"),
    production_approved: isProductionApprovedLibraryImage(file)
  };
}
async function scanDriveLibraryImages(env, userId, folderId, eligibility) {
  const root = String(folderId || env.UNTRACED_MASTER_ASSET_FOLDER_ID || DEFAULT_MASTER_ASSET_FOLDER_ID);
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(root)) throw new Error("Master asset library folder ID is invalid.");
  const queue = [{ id: root, depth: 0 }];
  const visited = new Set();
  const assets = [];
  let foldersRead = 0;
  while (queue.length && foldersRead < 1000 && assets.length < 20000) {
    const current = queue.shift();
    if (!current || visited.has(current.id) || current.depth > 10) continue;
    visited.add(current.id);
    foldersRead += 1;
    let pageToken = "";
    do {
      const params = new URLSearchParams({ q: "'" + current.id + "' in parents and trashed = false", pageSize: "1000", fields: "nextPageToken,files(id,name,mimeType,size,description,appProperties)" });
      if (pageToken) params.set("pageToken", pageToken);
      const response = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files?" + params.toString());
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error("Master asset library lookup failed (HTTP " + response.status + "): " + String(body.error?.message || "Drive permission or folder access is missing."));
      for (const file of body.files || []) {
        if (file.mimeType === "application/vnd.google-apps.folder") {
          if (queue.length + visited.size < 1000) queue.push({ id: String(file.id), depth: current.depth + 1 });
        } else if (eligibility(file)) {
          assets.push(libraryAssetRecord(file));
          if (assets.length >= 20000) break;
        }
      }
      pageToken = assets.length >= 20000 ? "" : String(body.nextPageToken || "");
    } while (pageToken);
  }
  return { assets, folders_read: foldersRead, truncated: queue.length > 0 || assets.length >= 20000 };
}
export async function listApprovedDriveLibraryImages(env, userId, folderId = "") {
  return scanDriveLibraryImages(env, userId, folderId, isProductionApprovedLibraryImage);
}
export async function listDriveLibraryReferenceImages(env, userId, folderId = "") {
  return scanDriveLibraryImages(env, userId, folderId, isReferenceEligibleLibraryImage);
}
export function selectDriveLibraryImageForScene(assets, scene, usedIds = new Set()) {
  const source = [scene?.location, scene?.title, scene?.image_prompt, scene?.narration_beat].filter(Boolean).join(" ").normalize("NFKC").toLocaleLowerCase();
  const tokens = [...new Set(source.match(/[\p{L}\p{N}]{2,}/gu) || [])]
    .filter((token) => !["with","from","into","their","this","that","scene","cinematic","image","background","student","students","आणि","मध्ये","एक"].includes(token));
  let best = null, bestScore = 0;
  for (const asset of assets || []) {
    if (!asset?.id || usedIds.has(asset.id)) continue;
    const props = asset.appProperties || {};
    const haystack = [asset.name, asset.description, asset.tags, asset.category, props.untraced_tags, props.tags, props.untraced_category, props.category]
      .filter(Boolean).join(" ").normalize("NFKC").toLocaleLowerCase();
    let score = 0;
    for (const token of tokens) if (haystack.includes(token)) score += token.length >= 7 ? 2 : 1;
    if (score > bestScore) { best = asset; bestScore = score; }
  }
  return bestScore >= 2 ? best : null;
}

export async function downloadPrivateDriveImage(env, userId, fileId) {
  if (!/^[A-Za-z0-9_-]{10,}$/.test(String(fileId || ""))) throw new Error("Private Drive scene image ID is invalid.");
  const response = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files/" + encodeURIComponent(fileId) + "?alt=media");
  if (!response.ok) throw new Error("Private Drive scene image download failed (HTTP " + response.status + ").");
  const bytes = await response.arrayBuffer();
  if (!bytes.byteLength || bytes.byteLength > 15 * 1024 * 1024) throw new Error("Private Drive scene image is empty or exceeds the download limit.");
  return new Uint8Array(bytes);
}
export async function handleGoogleDriveOAuthCallback(request, env) {
  const url = new URL(request.url); const state = url.searchParams.get("state") || ""; let userId = null;
  if (state && state.length <= 200) {
    const hash = await sha256(state);
    const row = await env.DB.prepare("SELECT user_id, expires_at FROM google_drive_oauth_states WHERE state_hash = ?").bind(hash).first();
    if (row) { await env.DB.prepare("DELETE FROM google_drive_oauth_states WHERE state_hash = ?").bind(hash).run(); if (Date.parse(row.expires_at) > Date.now()) userId = String(row.user_id); }
  }
  if (!userId) return null;
  if (url.searchParams.get("error")) { await notifyTelegram(env, userId, "Private Google Drive connection was cancelled. No video was uploaded or published."); return callbackPage("Google Drive authorization was cancelled."); }
  const code = url.searchParams.get("code"); if (!code) return callbackPage("Google did not return an authorization code.");
  try {
    const config = oauthConfig(env);
    const response = await fetch(GOOGLE_TOKEN, { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" }, body: new URLSearchParams({ code, client_id: config.client_id, client_secret: config.client_secret, redirect_uri: config.redirect_uri, grant_type: "authorization_code" }) });
    const payload = await response.json();
    if (!response.ok || !payload.access_token || !payload.refresh_token) throw new Error(payload.error_description || payload.error || "Google did not return an offline Drive refresh token.");
    const grantedScopes = new Set(String(payload.scope || "").split(/\s+/));
    if (!grantedScopes.has(DRIVE_FILE_SCOPE) || !grantedScopes.has(DRIVE_READONLY_SCOPE)) throw new Error("Google did not grant both private Drive file and read-only library permissions. Reconnect with /connectdrive.");
    const ciphertext = await encryptYoutubeToken(env, { access_token: payload.access_token, refresh_token: payload.refresh_token, expires_at: Date.now() + Number(payload.expires_in || 3600) * 1000, scope: DRIVE_FILE_SCOPE + " " + DRIVE_READONLY_SCOPE });
    await env.DB.prepare("INSERT INTO google_drive_tokens (user_id, ciphertext, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET ciphertext=excluded.ciphertext, updated_at=excluded.updated_at").bind(userId, ciphertext, new Date().toISOString()).run();
    const youtubeConnection = await env.DB.prepare("SELECT user_id FROM youtube_publish_tokens WHERE user_id = ?").bind(userId).first();
    await notifyTelegram(env, userId, youtubeConnection
      ? "✅ UNTRACED — All Connections Successful\nYouTube: Connected\nPrivate Google Drive: Connected\nBoth refresh tokens are encrypted separately. Nothing was published."
      : "Private Google Drive connected securely. Your Drive refresh token is encrypted separately. YouTube: Not connected — use /connectyoutube. Nothing was published.");
    return callbackPage("Private Google Drive is connected securely. Return to Telegram.", true);
  } catch (error) { console.error("Google Drive OAuth callback failed", error); await notifyTelegram(env, userId, "Private Google Drive connection failed: " + String(error?.message || error).slice(0, 300) + ". No video was published."); return callbackPage("Google Drive connection failed. Return to Telegram."); }
}

async function notifyTelegram(env, userId, message) {
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: Number(userId), text: String(message).slice(0, 3500) })
  });
  const result = await response.json();
  if (!response.ok || !result.ok) throw new Error(result.description || "Telegram notification failed.");
}
function callbackPage(message, ok = false) {
  const safe = String(message).replace(/[&<>"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[char]));
  return new Response(`<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>UNTRACED YouTube publishing</title></head><body style="font:16px system-ui;max-width:560px;margin:48px auto;padding:0 20px"><h2>UNTRACED</h2><p>${safe}</p><p>Return to Telegram to continue.</p></body></html>`, { status: ok ? 200 : 400, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}
export async function handleYoutubePublishOAuthCallback(request, env) {
  const url = new URL(request.url);
  let userId = null;
  const state = url.searchParams.get("state") || "";
  if (state && state.length <= 200) {
    const hash = await sha256(state);
    const row = await env.DB.prepare("SELECT user_id, expires_at FROM youtube_publish_oauth_states WHERE state_hash = ?").bind(hash).first();
    if (row) {
      await env.DB.prepare("DELETE FROM youtube_publish_oauth_states WHERE state_hash = ?").bind(hash).run();
      if (Date.parse(row.expires_at) > Date.now()) userId = String(row.user_id);
    }
  }
  if (!userId) return null;
  if (url.searchParams.get("error")) {
    await notifyTelegram(env, userId, "YouTube publishing connection was cancelled. No video was published.");
    return callbackPage("YouTube authorization was cancelled.");
  }
  const code = url.searchParams.get("code");
  if (!code) return callbackPage("Google did not return an authorization code.");
  try {
    const config = oauthConfig(env);
    const response = await fetch(GOOGLE_TOKEN, {
      method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ code, client_id: config.client_id, client_secret: config.client_secret, redirect_uri: config.redirect_uri, grant_type: "authorization_code" })
    });
    const payload = await response.json();
    if (!response.ok || !payload.access_token || !payload.refresh_token) throw new Error(payload.error_description || payload.error || "Google did not return an offline refresh token.");
    const grantedScopes = new Set(String(payload.scope || "").split(/\s+/));
    if (!grantedScopes.has(YOUTUBE_UPLOAD_SCOPE)) throw new Error("Google did not grant YouTube upload permission.");
    const token = { access_token: payload.access_token, refresh_token: payload.refresh_token, expires_at: Date.now() + Number(payload.expires_in || 3600) * 1000, scope: YOUTUBE_UPLOAD_SCOPE };
    const ciphertext = await encryptYoutubeToken(env, token);
    await env.DB.prepare("INSERT INTO youtube_publish_tokens (user_id, ciphertext, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET ciphertext=excluded.ciphertext, updated_at=excluded.updated_at")
      .bind(userId, ciphertext, new Date().toISOString()).run();
    const driveConnection = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(userId).first();
    await notifyTelegram(env, userId, driveConnection
      ? "✅ UNTRACED — All Connections Successful\nYouTube: Connected\nPrivate Google Drive: Connected\nBoth refresh tokens are encrypted separately. Nothing was published."
      : "YouTube publishing connected securely. Your refresh token is encrypted before storage. Private Google Drive: Not connected — use /connectdrive. Nothing was published.");
    return callbackPage("YouTube publishing is connected securely. You can return to Telegram.", true);
  } catch (error) {
    console.error("YouTube publishing OAuth callback failed", error);
    await notifyTelegram(env, userId, "YouTube publishing connection failed: " + String(error?.message || error).slice(0, 300) + ". No video was published.");
    return callbackPage("YouTube connection failed. Return to Telegram and retry.");
  }
}
async function getAccessToken(env, userId) {
  const row = await env.DB.prepare("SELECT ciphertext FROM youtube_publish_tokens WHERE user_id = ?").bind(String(userId)).first();
  if (!row?.ciphertext) throw new Error("Connect YouTube first with /connectyoutube.");
  const token = await decryptYoutubeToken(env, row.ciphertext);
  if (token.access_token && Number(token.expires_at) > Date.now() + 60000) return token.access_token;
  const config = oauthConfig(env);
  const response = await fetch(GOOGLE_TOKEN, {
    method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_id: config.client_id, client_secret: config.client_secret, refresh_token: token.refresh_token, grant_type: "refresh_token" })
  });
  const payload = await response.json();
  if (!response.ok || !payload.access_token) throw new Error(payload.error_description || payload.error || "YouTube token refresh failed. Reconnect with /connectyoutube.");
  token.access_token = payload.access_token;
  token.expires_at = Date.now() + Number(payload.expires_in || 3600) * 1000;
  const ciphertext = await encryptYoutubeToken(env, token);
  await env.DB.prepare("UPDATE youtube_publish_tokens SET ciphertext = ?, updated_at = ? WHERE user_id = ?")
    .bind(ciphertext, new Date().toISOString(), String(userId)).run();
  return token.access_token;
}
async function findOrCreatePrivateFolder(env, userId) {
  const query = "name = 'UNTRACED_PRIVATE_STORAGE' and mimeType = 'application/vnd.google-apps.folder' and trashed = false";
  const searchUrl = "https://www.googleapis.com/drive/v3/files?" + new URLSearchParams({ q: query, spaces: "drive", fields: "files(id,name)", pageSize: "10" });
  const search = await driveApiFetch(env, userId, searchUrl);
  const found = await search.json().catch(() => ({}));
  if (!search.ok) throw new Error("Private Google Drive folder lookup failed: " + String(found.error?.message || search.status));
  if (found.files?.length) return String(found.files[0].id);
  const create = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files?fields=id,name", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ name: "UNTRACED_PRIVATE_STORAGE", mimeType: "application/vnd.google-apps.folder" })
  });
  const folder = await create.json().catch(() => ({}));
  if (!create.ok || !folder.id) throw new Error("Private Google Drive folder creation failed: " + String(folder.error?.message || create.status));
  return String(folder.id);
}
// Inventory all app-owned assets in this user's private storage folder.
// Includes character references, manifests and transparent rig body parts.
export async function listPrivateDriveCharacterAssetInventory(env, userId) {
  const folderId = await findOrCreatePrivateFolder(env, userId);
  const files = [];
  let pageToken = "";
  do {
    const params = new URLSearchParams({
      q: "'" + folderId + "' in parents and trashed = false",
      spaces: "drive", pageSize: "1000",
      fields: "nextPageToken,files(id,name,size,mimeType,appProperties)"
    });
    if (pageToken) params.set("pageToken", pageToken);
    const response = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files?" + params.toString());
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error("Private Drive asset inventory failed (HTTP " + response.status + "): " + String(body.error?.message || "Drive lookup failed."));
    files.push(...(body.files || []));
    if (files.length > 20000) throw new Error("Private Drive asset inventory exceeded the safe 20,000-file scan limit; refusing a partial asset match.");
    pageToken = String(body.nextPageToken || "");
  } while (pageToken);
  return files;
}

export function isApprovedYoutubeAutoPublishReady(project) {
  const variants = project?.render?.variants || {};
  const metadata = project?.metadata?.platforms || {};
  const isLongFormStory = project?.content_mode === "story_long_form"
    || project?.output_profile?.kind === "youtube_long_video";
  const selectedTargets = isLongFormStory
    ? ["youtube_long"]
    : ["youtube_shorts", "youtube_long"];
  const required = selectedTargets.filter((key) =>
    Object.prototype.hasOwnProperty.call(metadata, key)
  );
  const hasApprovedYoutubeAsset = required.length > 0 && required.every((key) =>
    metadata[key]?.status === "approved" &&
    Boolean(variants[key === "youtube_shorts" ? "9:16" : "16:9"]?.drive_file_id)
  );
  return project?.status === "metadata_approved"
    && project?.metadata?.status === "approved"
    && project?.render?.approval_scope === "entire_package"
    && project?.render?.status === "approved"
    && required.length > 0
    && required.every((key) => metadata[key]?.status === "approved")
    && hasApprovedYoutubeAsset;
}

export async function deriveRenderUploadToken(env) {
  // Prefer the rotated v2 derivation so a previously exposed v1 token is no longer accepted.
  const clientSecret = String(env.GOOGLE_OAUTH_CLIENT_SECRET || "");
  if (clientSecret) {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + clientSecret));
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  }
  return "";
}
export async function handleDemoAssetUpload(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
  if (request.method !== "POST") return Response.json({ error: "Method not allowed" }, { status: 405 });
  try {
    const form = await request.formData();
    const jobId = String(form.get("job_id") || "");
    const userId = String(form.get("user_id") || "");
    const file = form.get("video");
    if (!/^[A-Za-z0-9-]{16,80}$/.test(jobId) || !/^[1-9]\d{0,19}$/.test(userId) ||
        !file || typeof file.arrayBuffer !== "function") {
      return Response.json({ error: "Invalid demo job, private-chat user, or video upload." }, { status: 400 });
    }
    if (Number(file.size || 0) <= 0 || Number(file.size || 0) > 49 * 1024 * 1024) {
      return Response.json({ error: "Demo video must be between 1 byte and 49 MB." }, { status: 413 });
    }
    const job = await env.DB.prepare("SELECT chat_id FROM demo_jobs WHERE id = ?").bind(jobId).first();
    if (!job || String(job.chat_id) !== userId) return Response.json({ error: "Demo job owner mismatch." }, { status: 403 });
    const folderId = await findOrCreatePrivateFolder(env, userId);
    const filename = "UNTRACED_2D_DEMO_" + jobId + ".mp4";
    const metadata = {
      name: filename,
      mimeType: "video/mp4",
      parents: [folderId],
      appProperties: { untraced_demo_job_id: jobId, untraced_temporary: "true" }
    };
    const bytes = await file.arrayBuffer();
    const init = await driveApiFetch(env, userId, "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,size,mimeType", {
      method: "POST",
      headers: {
        "content-type": "application/json; charset=UTF-8",
        "x-upload-content-type": "video/mp4",
        "x-upload-content-length": String(bytes.byteLength)
      },
      body: JSON.stringify(metadata)
    });
    if (!init.ok) throw new Error("Private Google Drive upload initialization failed: " + (await init.text()).slice(0, 300));
    const uploadUrl = init.headers.get("location");
    if (!uploadUrl || !uploadUrl.startsWith("https://www.googleapis.com/upload/drive/v3/files")) {
      throw new Error("Google Drive did not return a valid resumable upload URL.");
    }
    const upload = await fetch(uploadUrl, { method: "PUT", headers: { "content-type": "video/mp4" }, body: bytes });
    const saved = await upload.json();
    if (!upload.ok || !saved.id) throw new Error("Private Google Drive upload failed: " + String(saved.error?.message || upload.status));
    return Response.json({
      ok: true, job_id: jobId, drive_file_id: String(saved.id),
      drive_file_name: filename, size_bytes: Number(saved.size || file.size),
      folder: "UNTRACED_PRIVATE_STORAGE", visibility: "private"
    });
  } catch (error) {
    console.error("Private 2D demo review upload failed", error);
    return Response.json({ error: String(error?.message || error).slice(0, 500) }, { status: 500 });
  }
}

export async function handleRenderAssetUpload(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
  if (request.method !== "POST") return Response.json({ error: "Method not allowed" }, { status: 405 });
  try {
    const form = await request.formData();
    const projectId = String(form.get("project_id") || "");
    const userId = String(form.get("user_id") || "");
    const aspect = String(form.get("aspect") || "");
    const file = form.get("video");
    if (!projectId || !/^\d+$/.test(userId) || !["9:16", "16:9", "4:5"].includes(aspect) || !file || typeof file.arrayBuffer !== "function") {
      return Response.json({ error: "Invalid project, user, aspect, or video upload." }, { status: 400 });
    }
    // Cloudflare Worker request-body ceiling is 100 MB; keep headroom for multipart framing.
    // Telegram's 50 MB limit is not a Drive storage limit.
    if (Number(file.size || 0) <= 0 || Number(file.size || 0) > 95 * 1024 * 1024) {
      return Response.json({ error: "Video must be between 1 byte and 95 MB for this upload route." }, { status: 413 });
    }
    const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
    if (!row || String(row.user_id) !== userId) return Response.json({ error: "Project not found or owner mismatch." }, { status: 404 });
    const project = JSON.parse(row.project_json || "{}");
    if (String(project.owner_user_id || "") !== userId) return Response.json({ error: "Project owner mismatch." }, { status: 403 });
    const folderId = await findOrCreatePrivateFolder(env, userId);
    const filename = "UNTRACED_" + projectId.replace(/[^A-Za-z0-9_-]/g, "_") + "_" + aspect.replace(":", "x") + ".mp4";
    const metadata = { name: filename, mimeType: "video/mp4", parents: [folderId], appProperties: { untraced_project_id: projectId, untraced_aspect: aspect, untraced_temporary: "true" } };
    const bytes = await file.arrayBuffer();
    const init = await driveApiFetch(env, userId, "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,size,mimeType", {
      method: "POST",
      headers: {
        "content-type": "application/json; charset=UTF-8",
        "x-upload-content-type": "video/mp4",
        "x-upload-content-length": String(bytes.byteLength)
      },
      body: JSON.stringify(metadata)
    });
    if (!init.ok) throw new Error("Private Google Drive upload initialization failed: " + (await init.text()).slice(0, 300));
    const uploadUrl = init.headers.get("location");
    if (!uploadUrl || !uploadUrl.startsWith("https://www.googleapis.com/upload/drive/v3/files")) throw new Error("Google Drive did not return a valid resumable upload URL.");
    const upload = await fetch(uploadUrl, { method: "PUT", headers: { "content-type": "video/mp4" }, body: bytes });
    const saved = await upload.json();
    if (!upload.ok || !saved.id) throw new Error("Private Google Drive upload failed: " + String(saved.error?.message || upload.status));
    project.render = { ...(project.render || {}), variants: { ...(project.render?.variants || {}) } };
    project.render.variants[aspect] = { ...(project.render.variants[aspect] || {}), drive_file_id: String(saved.id), drive_file_name: filename, drive_file_size: Number(saved.size || file.size), drive_saved_at: new Date().toISOString() };
    project.updated_at = new Date().toISOString();
    await env.DB.prepare("UPDATE projects SET updated_at = ?, project_json = ? WHERE project_id = ?")
      .bind(project.updated_at, JSON.stringify(project), projectId).run();
    return Response.json({ ok: true, project_id: projectId, aspect, drive_file_id: String(saved.id), drive_file_name: filename, size_bytes: Number(saved.size || file.size) });
  } catch (error) {
    console.error("Private render asset upload failed", error);
    return Response.json({ error: String(error?.message || error).slice(0, 500) }, { status: 500 });
  }
}
export async function handleReelAssetUpload(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
  if (request.method !== "POST") return Response.json({ error: "Method not allowed" }, { status: 405 });
  try {
    const form = await request.formData();
    const projectId = String(form.get("project_id") || "");
    const userId = String(form.get("user_id") || "");
    const file = form.get("video");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d{1,20}$/.test(userId) || !file || typeof file.arrayBuffer !== "function") {
      return Response.json({ error: "Invalid Reel project, owner, or video." }, { status: 400 });
    }
    if (Number(file.size || 0) <= 0 || Number(file.size || 0) > 49 * 1024 * 1024) {
      return Response.json({ error: "Reel MP4 must be between 1 byte and 49 MB." }, { status: 413 });
    }
    const row = await env.DB.prepare("SELECT user_id, status FROM reel_projects WHERE project_id = ?").bind(projectId).first();
    if (!row || String(row.user_id) !== userId) return Response.json({ error: "Reel project not found or owner mismatch." }, { status: 404 });
    if (row.status !== "rendering") return Response.json({ error: "Reel project is no longer rendering." }, { status: 409 });
    const folderId = await findOrCreatePrivateFolder(env, userId);
    const filename = "UNTRACED_REEL_" + projectId.replace(/[^A-Za-z0-9_-]/g, "_") + "_9x16.mp4";
    const metadata = {
      name: filename, mimeType: "video/mp4", parents: [folderId],
      appProperties: { untraced_project_id: projectId, untraced_asset_type: "reel_output", untraced_aspect: "9:16" }
    };
    const bytes = await file.arrayBuffer();
    const init = await driveApiFetch(env, userId, "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,size,mimeType", {
      method: "POST",
      headers: { "content-type": "application/json; charset=UTF-8", "x-upload-content-type": "video/mp4", "x-upload-content-length": String(bytes.byteLength) },
      body: JSON.stringify(metadata)
    });
    if (!init.ok) throw new Error("Private Drive Reel upload initialization failed: " + (await init.text()).slice(0, 300));
    const uploadUrl = init.headers.get("location");
    if (!uploadUrl || !uploadUrl.startsWith("https://www.googleapis.com/upload/drive/v3/files")) throw new Error("Google Drive returned an invalid Reel upload URL.");
    const upload = await fetch(uploadUrl, { method: "PUT", headers: { "content-type": "video/mp4" }, body: bytes });
    const saved = await upload.json().catch(() => ({}));
    if (!upload.ok || !saved.id) throw new Error("Private Google Drive Reel upload failed: " + String(saved.error?.message || upload.status));
    const now = new Date().toISOString();
    const updated = await env.DB.prepare(
      "UPDATE reel_projects SET status = 'awaiting_video_approval', drive_file_id = ?, drive_file_name = ?, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'rendering'"
    ).bind(String(saved.id), filename, now, projectId, userId).run();
    if (!Number(updated?.meta?.changes || 0)) return Response.json({ error: "Reel project changed while uploading; Drive checkpoint preserved." }, { status: 409 });
    await finishCurrentStudioProjectJob(env.DB, projectId, userId, "succeeded", {
      drive_file_id: String(saved.id), drive_file_name: filename
    });
    return Response.json({ ok: true, project_id: projectId, drive_file_id: String(saved.id), drive_file_name: filename, size_bytes: Number(saved.size || file.size), status: "awaiting_video_approval" });
  } catch (error) {
    console.error("Private Reel output upload failed", error);
    return Response.json({ error: String(error?.message || error).slice(0, 500) }, { status: 500 });
  }
}

export async function publishYoutubeDriveVideo(env, userId, driveFileId, metadata) {
  const youtubeAccessToken = await getAccessToken(env, userId);
  if (!/^[A-Za-z0-9_-]{10,}$/.test(String(driveFileId || ""))) throw new Error("Private Google Drive video ID is invalid.");
  const mediaResponse = await driveApiFetch(env, userId, "https://www.googleapis.com/drive/v3/files/" + encodeURIComponent(driveFileId) + "?alt=media");
  if (!mediaResponse.ok) throw new Error("Private Google Drive video download failed with HTTP " + mediaResponse.status + ".");
  const video = await mediaResponse.arrayBuffer();
  if (!video.byteLength || video.byteLength > 49 * 1024 * 1024) throw new Error("Private Drive video is empty or exceeds the 49 MB worker upload limit.");
  const privacyStatus = ["private", "unlisted", "public"].includes(metadata.visibility) ? metadata.visibility : "private";
  const tags = Array.isArray(metadata.tags) ? metadata.tags.map(value => String(value).trim()).filter(Boolean).slice(0, 30) : [];
  const categoryIds = { "Autos & Vehicles": "2", "Film & Animation": "1", "Music": "10", "Pets & Animals": "15", "Sports": "17", "Travel & Events": "19", "Gaming": "20", "People & Blogs": "22", "Comedy": "23", "Entertainment": "24", "News & Politics": "25", "Howto & Style": "26", "Education": "27", "Science & Technology": "28", "Nonprofits & Activism": "29" };
  const categoryId = String(metadata.category_id || categoryIds[String(metadata.category || "")] || "24");
  const body = {
    snippet: {
      title: String(metadata.title || "").slice(0, 100),
      description: [String(metadata.description || metadata.caption || ""), ...(metadata.hashtags || [])].join("\n").slice(0, 5000),
      tags,
      categoryId
    },
    status: { privacyStatus, selfDeclaredMadeForKids: metadata.made_for_kids === true }
  };
  if (!body.snippet.title) throw new Error("YouTube title is required before publishing.");
  const init = await fetch(YOUTUBE_UPLOAD_URL + "?uploadType=resumable&part=snippet,status", {
    method: "POST",
    headers: {
      authorization: "Bearer " + youtubeAccessToken,
      "content-type": "application/json; charset=UTF-8",
      "x-upload-content-type": "video/mp4",
      "x-upload-content-length": String(video.byteLength)
    },
    body: JSON.stringify(body)
  });
  if (!init.ok) throw new Error("YouTube upload initialization failed (HTTP " + init.status + "): " + (await init.text()).slice(0, 300));
  const uploadUrl = init.headers.get("location");
  if (!uploadUrl || !uploadUrl.startsWith("https://www.googleapis.com/")) throw new Error("YouTube did not return a valid resumable upload URL.");
  const uploaded = await fetch(uploadUrl, { method: "PUT", headers: { "content-type": "video/mp4" }, body: video });
  const result = await uploaded.json().catch(() => ({}));
  if (!uploaded.ok || !result.id) throw new Error("YouTube video upload failed (HTTP " + uploaded.status + "): " + String(result.error?.message || "No video ID returned."));
  return { video_id: String(result.id), url: "https://www.youtube.com/watch?v=" + result.id, status: "published", privacy_status: privacyStatus };
}


export async function handleRenderDialogueAudioUpload(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
  if (request.method !== "POST") return Response.json({ error: "Method not allowed" }, { status: 405 });
  try {
    const form = await request.formData();
    const projectId = String(form.get("project_id") || "");
    const userId = String(form.get("user_id") || "");
    const file = form.get("audio");
    const turns = Math.max(0, Math.floor(Number(form.get("turns") || 0)));
    const duration = Number(form.get("duration_seconds") || 0);
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d+$/.test(userId) ||
        !file || typeof file.arrayBuffer !== "function" || turns < 1 ||
        !Number.isFinite(duration) || duration <= 0) {
      return Response.json({ error: "Invalid project, user, dialogue audio, or audio metadata." }, { status: 400 });
    }
    if (Number(file.size || 0) <= 44 || Number(file.size || 0) > 49 * 1024 * 1024) {
      return Response.json({ error: "Dialogue WAV must be larger than a WAV header and no larger than 49 MB." }, { status: 413 });
    }
    const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
    if (!row || String(row.user_id) !== userId) return Response.json({ error: "Project not found or owner mismatch." }, { status: 404 });
    const project = JSON.parse(row.project_json || "{}");
    if (String(project.owner_user_id || "") !== userId) return Response.json({ error: "Project owner mismatch." }, { status: 403 });

    const filename = "UNTRACED_" + projectId.replace(/[^A-Za-z0-9_-]/g, "_") + "_character_dialogue.wav";
    const bytes = await file.arrayBuffer();
    const digestBytes = await crypto.subtle.digest("SHA-256", bytes);
    const digest = [...new Uint8Array(digestBytes)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
    const current = project.voice?.character_dialogue || {};
    if (current.drive_file_id && current.sha256 === digest) {
      return Response.json({
        ok: true, reused_existing: true, drive_file_id: current.drive_file_id,
        drive_file_name: current.drive_file_name || filename, sha256: digest
      });
    }

    const folderId = await findOrCreatePrivateFolder(env, userId);
    const metadata = {
      name: filename, mimeType: "audio/wav", parents: [folderId],
      appProperties: {
        untraced_project_id: projectId, untraced_asset_type: "dialogue_audio",
        untraced_temporary: "true", untraced_sha256: digest
      }
    };
    const multipart = new FormData();
    multipart.append("metadata", new Blob([JSON.stringify(metadata)], { type: "application/json" }));
    multipart.append("file", new Blob([bytes], { type: "audio/wav" }), filename);
    const upload = await driveApiFetch(env, userId,
      "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,size,mimeType",
      { method: "POST", body: multipart }
    );
    const saved = await upload.json().catch(() => ({}));
    if (!upload.ok || !saved.id) throw new Error("Private Drive dialogue audio upload failed: " + String(saved.error?.message || upload.status));
    project.voice = {
      ...(project.voice || {}),
      character_dialogue: {
        ...current, status: "ready", provider: "Mithi v1 Edge",
        model_id: "Oomni/mithi-v1-edge", track_type: "scene_aligned_character_dialogue",
        turns, duration_seconds: Number(duration.toFixed(3)),
        drive_file_id: String(saved.id), drive_file_name: filename,
        drive_file_size: Number(saved.size || bytes.byteLength),
        sha256: digest, generated_at: new Date().toISOString()
      }
    };
    project.updated_at = new Date().toISOString();
    await env.DB.prepare("UPDATE projects SET updated_at = ?, project_json = ? WHERE project_id = ?")
      .bind(project.updated_at, JSON.stringify(project), projectId).run();
    return Response.json({
      ok: true, project_id: projectId, drive_file_id: String(saved.id),
      drive_file_name: filename, size_bytes: Number(saved.size || bytes.byteLength), sha256: digest
    });
  } catch (error) {
    console.error("Private dialogue audio checkpoint upload failed", error);
    return Response.json({ error: String(error?.message || error).slice(0, 500) }, { status: 500 });
  }
}

export async function handleRenderDialogueAudioDownload(request, env) {
  const expected = await deriveRenderUploadToken(env);
  const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
  if (request.method !== "GET") return Response.json({ error: "Method not allowed" }, { status: 405 });
  if (!env.DB) return Response.json({ error: "Database unavailable" }, { status: 503 });
  const url = new URL(request.url);
  const projectId = String(url.searchParams.get("project_id") || "");
  const userId = String(url.searchParams.get("user_id") || "");
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d+$/.test(userId)) {
    return Response.json({ error: "Invalid project or user." }, { status: 400 });
  }
  const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
  if (!row || String(row.user_id) !== userId) return Response.json({ error: "Project owner mismatch." }, { status: 403 });
  let project;
  try { project = JSON.parse(row.project_json || "{}"); } catch { return Response.json({ error: "Invalid project data." }, { status: 409 }); }
  if (String(project.owner_user_id || "") !== userId) return Response.json({ error: "Project owner mismatch." }, { status: 403 });
  const checkpoint = project.voice?.character_dialogue || {};
  if (!checkpoint.drive_file_id || checkpoint.provider !== "Mithi v1 Edge") {
    return Response.json({ error: "No saved Mithi dialogue audio checkpoint exists." }, { status: 404 });
  }
  try {
    const media = await driveApiFetch(env, userId,
      "https://www.googleapis.com/drive/v3/files/" + encodeURIComponent(checkpoint.drive_file_id) + "?alt=media"
    );
    if (!media.ok) throw new Error("Private Drive dialogue audio download failed with HTTP " + media.status);
    const bytes = await media.arrayBuffer();
    if (!bytes.byteLength || bytes.byteLength > 49 * 1024 * 1024) throw new Error("Saved dialogue audio is empty or exceeds the download limit.");
    return new Response(bytes, {
      headers: {
        "content-type": "audio/wav", "cache-control": "no-store",
        "content-length": String(bytes.byteLength),
        "x-content-sha256": String(checkpoint.sha256 || "")
      }
    });
  } catch (error) {
    return Response.json({ error: String(error?.message || error).slice(0, 400) }, { status: 502 });
  }
}
