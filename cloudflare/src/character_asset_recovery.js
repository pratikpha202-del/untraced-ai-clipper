/**
 * Resume character rig generation once the Workers AI daily Neuron allocation
 * has reset. A single synthetic /render workflow is queued per project per UTC
 * day; the Telegram handler reuses the saved Drive checkpoints and generates
 * only missing assets.
 */
export async function resumePausedCharacterAssetProjects(env, now = new Date()) {
  if (!env?.DB || !env?.TELEGRAM_WORKFLOW) return { checked: 0, queued: 0 };
  const utcDay = now.toISOString().slice(0, 10);
  const result = await env.DB.prepare(
    "SELECT p.project_id, p.user_id FROM projects p " +
    "WHERE json_extract(p.project_json, '$.production.character_asset_generation.status') = 'paused_daily_neuron_limit' " +
    "AND COALESCE(json_extract(p.project_json, '$.production.character_asset_generation.paused_at'), '') != '' " +
    "AND date(json_extract(p.project_json, '$.production.character_asset_generation.paused_at')) < date(?) " +
    "AND json_extract(p.project_json, '$.script.status') = 'approved' " +
    "AND json_extract(p.project_json, '$.images.qc.status') = 'passed' " +
    "AND EXISTS (SELECT 1 FROM google_drive_tokens t WHERE t.user_id = p.user_id) " +
    "AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) " +
    "ORDER BY p.updated_at ASC LIMIT 5"
  ).bind(utcDay).all();

  let queued = 0;
  for (const row of result.results || []) {
    const projectId = String(row.project_id || "");
    const userId = Number(row.user_id);
    if (!projectId || !Number.isSafeInteger(userId) || userId <= 0) continue;
    const update = {
      message: {
        message_id: 0,
        date: Math.floor(now.getTime() / 1000),
        from: { id: userId, is_bot: false },
        chat: { id: userId, type: "private" },
        text: "/render"
      }
    };
    const workflowId = "resume-character-assets-" + projectId + "-" + utcDay;
    try {
      await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update } });
      queued += 1;
      console.log("Queued daily Neuron-reset character asset resume", projectId, utcDay);
    } catch (error) {
      if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
        console.error("Could not queue daily character asset resume", projectId, error);
      }
    }
  }
  return { checked: (result.results || []).length, queued };
}
