import { deletePrivateDriveProjectTemporaryAssets } from "./youtube_publishing.js";

const ACTIVE_PUBLISH_STATES = new Set(["uploading", "unknown"]);

function changed(result) {
  return Number(result?.meta?.changes ?? result?.meta?.rows_written ?? 0) > 0;
}

function preservedCharacterData(project) {
  const production = project?.production || {};
  const bible = production.character_bible;
  const assets = production.character_assets;
  if (!bible && !assets) return null;
  return {
    character_bible: bible || null,
    character_assets: assets || {},
    character_asset_library_preserved: true
  };
}

export function buildCleanedProjectSnapshot(row, project, userId, cleanedAt, reason = "admin_clean") {
  return {
    project_id: String(row.project_id),
    owner_user_id: String(userId),
    topic: String(row.topic || "Cleaned project"),
    status: "cleanup_cancelled",
    created_at: String(row.created_at || cleanedAt),
    updated_at: String(cleanedAt),
    cleanup: { cancelled: true, cancelled_at: String(cleanedAt), reason },
    production: preservedCharacterData(project) || {}
  };
}

export async function prepareAdminCleanup(db, adminUserId, chatId, now = Date.now()) {
  if (!db?.prepare || !String(adminUserId || "") || !String(chatId || "") || String(adminUserId) !== String(chatId)) {
    throw new Error("Admin cleanup requires the Admin account in its own private Telegram chat.");
  }
  const userId = String(adminUserId);
  const [projects, demos, activePublishes, commentaryProjects] = await Promise.all([
    db.prepare("SELECT project_id, project_json FROM projects WHERE user_id = ?").bind(userId).all(),
    db.prepare("SELECT COUNT(*) AS count FROM demo_jobs WHERE chat_id = ?").bind(String(chatId)).first(),
    db.prepare("SELECT COUNT(*) AS count FROM publishing_jobs WHERE user_id = ? AND status IN ('uploading','unknown')").bind(userId).first(),
    db.prepare("SELECT COUNT(*) AS count FROM commentary_projects WHERE user_id = ?").bind(userId).first()
  ]);
  const projectRows = projects.results || [];
  const token = crypto.randomUUID();
  const createdAt = new Date(now).toISOString();
  const expiresAt = new Date(now + 5 * 60 * 1000).toISOString();
  await db.prepare(
    "INSERT INTO cleanup_confirmations (token, admin_user_id, chat_id, expires_at, created_at) VALUES (?, ?, ?, ?, ?)"
  ).bind(token, userId, String(chatId), expiresAt, createdAt).run();
  return {
    token,
    project_count: projectRows.length,
    demo_job_count: Number(demos?.count || 0),
    commentary_project_count: Number(commentaryProjects?.count || 0),
    active_publish_count: Number(activePublishes?.count || 0),
    expires_at: expiresAt,
    protected_assets: projectRows.reduce((count, row) => {
      try {
        const data = preservedCharacterData(JSON.parse(row.project_json || "{}"));
        return count + (data?.character_assets ? Object.keys(data.character_assets).length : 0);
      } catch { return count; }
    }, 0)
  };
}

export async function confirmAdminCleanup(env, adminUserId, chatId, token, now = Date.now()) {
  const db = env?.DB;
  if (!db?.prepare || !String(adminUserId || "") || !String(chatId || "") || String(adminUserId) !== String(chatId) || !String(token || "")) {
    throw new Error("Cleanup confirmation is valid only in the Admin private Telegram chat.");
  }
  const inFlight = await db.prepare(
    "SELECT COUNT(*) AS count FROM publishing_jobs WHERE user_id = ? AND status IN ('uploading','unknown')"
  ).bind(String(adminUserId)).first();
  if (Number(inFlight?.count || 0) > 0) {
    return { confirmed: false, reason: "active_publish", active_publish_count: Number(inFlight.count) };
  }
  const confirmation = await db.prepare(
    "SELECT token FROM cleanup_confirmations WHERE token = ? AND admin_user_id = ? AND chat_id = ? AND consumed_at IS NULL AND expires_at > ?"
  ).bind(String(token), String(adminUserId), String(chatId), new Date(now).toISOString()).first();
  if (!confirmation) return { confirmed: false, reason: "expired_or_invalid" };

  const consumedAt = new Date(now).toISOString();
  const consume = await db.prepare(
    "UPDATE cleanup_confirmations SET consumed_at = ? WHERE token = ? AND admin_user_id = ? AND chat_id = ? AND consumed_at IS NULL AND expires_at > ?"
  ).bind(consumedAt, String(token), String(adminUserId), String(chatId), consumedAt).run();
  if (!changed(consume)) return { confirmed: false, reason: "already_used" };

  const userId = String(adminUserId);
  const projects = await db.prepare(
    "SELECT project_id, topic, created_at, project_json FROM projects WHERE user_id = ?"
  ).bind(userId).all();
  let preservedAssets = 0;
  let driveFilesDeleted = 0;
  const driveCleanupFailures = [];
  for (const row of projects.results || []) {
    let project = {};
    try { project = JSON.parse(row.project_json || "{}"); } catch {}
    const minimal = buildCleanedProjectSnapshot(row, project, userId, consumedAt);
    preservedAssets += Object.keys(minimal.production?.character_assets || {}).length;
    await db.prepare(
      "UPDATE projects SET status = 'cleanup_cancelled', updated_at = ?, project_json = ? WHERE project_id = ? AND user_id = ?"
    ).bind(consumedAt, JSON.stringify(minimal), String(row.project_id), userId).run();
    try {
      const driveResult = await deletePrivateDriveProjectTemporaryAssets(
        env, userId, String(row.project_id)
      );
      driveFilesDeleted += Number(driveResult.deleted || 0);
    } catch (error) {
      driveCleanupFailures.push({
        project_id: String(row.project_id),
        error: String(error?.message || error).slice(0, 220)
      });
    }
  }

  await db.prepare("DELETE FROM callback_refs WHERE project_id IN (SELECT project_id FROM projects WHERE user_id = ?)").bind(userId).run();
  await db.prepare("DELETE FROM scene_prompt_claims WHERE project_id IN (SELECT project_id FROM projects WHERE user_id = ?)").bind(userId).run();
  await db.prepare("DELETE FROM comfyui_scene_jobs WHERE user_id = ?").bind(userId).run();
  await db.prepare("DELETE FROM comfyui_character_jobs WHERE user_id = ?").bind(userId).run();
  await db.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(userId).run();
  // Keep existing lock rows as fencing records until their leases expire. Lock acquisition and heartbeats reject cancelled projects, so active workflows cannot revive them.
  await db.prepare("DELETE FROM publishing_jobs WHERE user_id = ? AND status NOT IN ('uploading','unknown','published')").bind(userId).run();
  await db.prepare("DELETE FROM demo_jobs WHERE chat_id = ?").bind(String(chatId)).run();
  const commentaryRows = await db.prepare("SELECT project_id FROM commentary_projects WHERE user_id = ?").bind(userId).all();
  await db.prepare("DELETE FROM commentary_projects WHERE user_id = ?").bind(userId).run();
  await db.prepare("DELETE FROM user_latest_projects WHERE user_id = ?").bind(userId).run();
  await db.prepare("DELETE FROM cleanup_confirmations WHERE expires_at <= ? OR consumed_at IS NOT NULL").bind(consumedAt).run();
  return {
    confirmed: true,
    projects_cleared: (projects.results || []).length,
    commentary_projects_cleared: (commentaryRows.results || []).length,
    reusable_character_asset_sets_preserved: preservedAssets,
    temporary_drive_files_deleted: driveFilesDeleted,
    drive_cleanup_failures: driveCleanupFailures,
    uncertain_or_inflight_publish_records_preserved: true
  };
}
