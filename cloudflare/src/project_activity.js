/**
 * True only when the project is still the user's selected/latest project.
 * Workflows can outlive a project switch; stale workflows must not send alerts
 * or overwrite the single Telegram status card for a newer project.
 */
export async function isCurrentProjectForOwner(db, projectId) {
  if (!db || !projectId) return false;
  const row = await db.prepare(
    "SELECT p.project_id, active.project_id AS active_project_id " +
    "FROM projects p LEFT JOIN user_latest_projects active ON active.user_id = p.user_id " +
    "WHERE p.project_id = ?"
  ).bind(String(projectId)).first();
  return Boolean(row && (!row.active_project_id || String(row.active_project_id) === String(projectId)));
}
