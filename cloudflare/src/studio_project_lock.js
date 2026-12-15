const TERMINAL_STORY = new Set(["video_approved", "awaiting_metadata_approval", "metadata_approved", "published", "completed", "cancelled", "cleanup_cancelled"]);
const TERMINAL_COMMENTARY = new Set(["rejected", "cancelled", "completed", "published", "failed"]);
const TERMINAL_REELS = new Set(["video_approved", "rejected", "cancelled", "failed"]);

async function lockIsTerminal(db, row) {
  if (!row?.project_id) return true;
  if (row.project_type === "story") {
    const project = await db.prepare("SELECT status FROM projects WHERE project_id = ?").bind(row.project_id).first();
    // A lock whose project row was deleted by cleanup is an orphan, not an active job.
    return !project || TERMINAL_STORY.has(String(project.status || ""));
  }
  if (row.project_type === "news") {
    const project = await db.prepare("SELECT status FROM commentary_projects WHERE project_id = ?").bind(row.project_id).first();
    return !project || TERMINAL_COMMENTARY.has(String(project.status || ""));
  }
  if (row.project_type === "reels") {
    const project = await db.prepare("SELECT status FROM reel_projects WHERE project_id = ?").bind(row.project_id).first();
    return !project || TERMINAL_REELS.has(String(project.status || ""));
  }
  // Unknown lock types cannot be safely assumed active forever. The lock schema only
  // supports the three project types above; unknown records are stale and reclaimable.
  return true;
}

export async function claimStudioProjectLock(db, projectType, projectId, userId) {
  if (!db?.prepare || !["story", "news", "reels"].includes(String(projectType)) ||
      !String(projectId || "").trim() || !String(userId || "").trim()) {
    throw new Error("A D1 database, supported project type, project ID and user ID are required.");
  }
  const current = await db.prepare("SELECT project_type, project_id, user_id FROM studio_project_lock WHERE lock_key = 'active'").first();
  if (current && current.project_id === String(projectId)) return { acquired: true, active: current };
  if (current && !(await lockIsTerminal(db, current))) return { acquired: false, active: current };
  if (current) {
    await db.prepare("DELETE FROM studio_project_lock WHERE lock_key = 'active' AND project_id = ?").bind(current.project_id).run();
  }

  // Protect legacy projects created before this global lock was introduced.
  const legacyStory = await db.prepare(
    "SELECT project_id, topic, status FROM projects WHERE status NOT IN ('video_approved','awaiting_metadata_approval','metadata_approved','published','completed','cancelled','cleanup_cancelled') ORDER BY updated_at DESC LIMIT 1"
  ).first();
  if (legacyStory) return { acquired: false, active: { project_type: "story", ...legacyStory } };
  const legacyNews = await db.prepare(
    "SELECT project_id, topic, status FROM commentary_projects WHERE status NOT IN ('rejected','cancelled','completed','published','failed') ORDER BY updated_at DESC LIMIT 1"
  ).first();
  if (legacyNews) return { acquired: false, active: { project_type: "news", ...legacyNews } };
  const legacyReel = await db.prepare(
    "SELECT project_id, status FROM reel_projects WHERE status NOT IN ('video_approved','rejected','cancelled','failed') ORDER BY updated_at DESC LIMIT 1"
  ).first();
  if (legacyReel) return { acquired: false, active: { project_type: "reels", ...legacyReel } };

  const now = new Date().toISOString();
  const result = await db.prepare(
    "INSERT OR IGNORE INTO studio_project_lock (lock_key, project_type, project_id, user_id, created_at, updated_at) VALUES ('active', ?, ?, ?, ?, ?)"
  ).bind(String(projectType), String(projectId), String(userId), now, now).run();
  const verified = await db.prepare("SELECT project_type, project_id, user_id FROM studio_project_lock WHERE lock_key = 'active'").first();
  return { acquired: Boolean(Number(result?.meta?.changes || 0)) || verified?.project_id === String(projectId), active: verified || null };
}

export async function releaseStudioProjectLock(db, projectId) {
  if (!db?.prepare || !String(projectId || "").trim()) return false;
  const result = await db.prepare(
    "DELETE FROM studio_project_lock WHERE lock_key = 'active' AND project_id = ?"
  ).bind(String(projectId)).run();
  return Number(result?.meta?.changes || 0) > 0;
}

export async function inspectStudioProjectLock(db) {
  if (!db?.prepare) throw new Error("A D1 database is required.");
  const row = await db.prepare("SELECT project_type, project_id, user_id, created_at, updated_at FROM studio_project_lock WHERE lock_key = 'active'").first();
  if (row && await lockIsTerminal(db, row)) {
    await releaseStudioProjectLock(db, row.project_id);
    return null;
  }
  return row || null;
}
