const TERMINAL_STORY = new Set(["script_rejected", "rejected", "video_approved", "awaiting_metadata_approval", "metadata_approved", "published", "completed", "cancelled", "cleanup_cancelled"]);
const TERMINAL_COMMENTARY = new Set(["rejected", "cancelled", "completed", "published", "failed"]);
const TERMINAL_REELS = new Set(["video_approved", "rejected", "cancelled", "failed"]);

async function lockIsTerminal(db, row) {
  if (!row?.project_id) return true;
  if (row.project_type === "story") {
    const project = await db.prepare("SELECT status FROM projects WHERE project_id = ?").bind(row.project_id).first();
    return !project || TERMINAL_STORY.has(String(project.status || ""));
  }
  if (row.project_type === "news" || row.project_type === "deep") {
    const project = await db.prepare("SELECT status FROM commentary_projects WHERE project_id = ?").bind(row.project_id).first();
    return !project || TERMINAL_COMMENTARY.has(String(project.status || ""));
  }
  if (row.project_type === "reels") {
    const sourceVideoProject = await db.prepare("SELECT status FROM reel_projects WHERE project_id = ?").bind(row.project_id).first();
    if (sourceVideoProject) return TERMINAL_REELS.has(String(sourceVideoProject.status || ""));
    const generatedProject = await db.prepare(
      "SELECT status, project_json FROM projects WHERE project_id = ? AND json_extract(project_json, '$.content_mode') = 'reel_creator'"
    ).bind(row.project_id).first();
    return !generatedProject || TERMINAL_STORY.has(String(generatedProject.status || ""));
  }
  return true;
}

export async function claimStudioProjectLock(db, projectType, projectId, userId) {
  const type = String(projectType || "");
  const id = String(projectId || "").trim();
  const owner = String(userId || "").trim();
  if (!db?.prepare || !["story", "news", "deep", "reels"].includes(type) || !id || !owner) {
    throw new Error("A D1 database, supported project type, project ID and user ID are required.");
  }

  const current = await db.prepare(
    "SELECT project_type, project_id, user_id, created_at, updated_at FROM studio_project_locks WHERE project_id = ?"
  ).bind(id).first();
  if (current && (String(current.user_id) !== owner || String(current.project_type) !== type)) return { acquired: false, active: current };
  if (current && !(await lockIsTerminal(db, current))) return { acquired: true, active: current };
  if (current) {
    await db.prepare("DELETE FROM studio_project_locks WHERE project_id = ? AND user_id = ?")
      .bind(id, owner).run();
  }

  const now = new Date().toISOString();
  const result = await db.prepare(
    "INSERT OR IGNORE INTO studio_project_locks (project_id, project_type, user_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)"
  ).bind(id, type, owner, now, now).run();
  const verified = await db.prepare(
    "SELECT project_type, project_id, user_id, created_at, updated_at FROM studio_project_locks WHERE project_id = ?"
  ).bind(id).first();
  return {
    acquired: Boolean(Number(result?.meta?.changes || 0)) || (verified?.project_id === id && String(verified?.user_id) === owner),
    active: verified || null
  };
}

export async function releaseStudioProjectLock(db, projectId) {
  if (!db?.prepare || !String(projectId || "").trim()) return false;
  const result = await db.prepare(
    "DELETE FROM studio_project_locks WHERE project_id = ?"
  ).bind(String(projectId)).run();
  return Number(result?.meta?.changes || 0) > 0;
}

export async function listStudioProjectLocks(db, userId = null) {
  if (!db?.prepare) throw new Error("A D1 database is required.");
  const rows = userId == null
    ? await db.prepare("SELECT project_type, project_id, user_id, created_at, updated_at FROM studio_project_locks ORDER BY updated_at DESC").all()
    : await db.prepare("SELECT project_type, project_id, user_id, created_at, updated_at FROM studio_project_locks WHERE user_id = ? ORDER BY updated_at DESC").bind(String(userId)).all();
  const active = [];
  for (const row of rows.results || []) {
    if (await lockIsTerminal(db, row)) {
      await releaseStudioProjectLock(db, row.project_id);
    } else {
      active.push(row);
    }
  }
  return active;
}

export async function inspectStudioProjectLock(db) {
  const rows = await listStudioProjectLocks(db);
  return rows[0] || null;
}
