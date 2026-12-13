/**
 * Resume legacy Neuron-paused character jobs immediately through the local Colab GPU queue.
 * The synthetic /render workflow reuses private Drive checkpoints and generates
 * only missing assets; the local worker never falls back to Workers AI.
 */
export async function resumePausedCharacterAssetProjects(env, now = new Date()) {
  if (!env?.DB || !env?.TELEGRAM_WORKFLOW) return { checked: 0, queued: 0 };
  const utcDay = now.toISOString().slice(0, 10);
  const result = await env.DB.prepare(
    "SELECT p.project_id, p.user_id FROM projects p " +
    "WHERE (json_extract(p.project_json, '$.production.character_asset_generation.status') = 'paused_daily_neuron_limit' " +
    "OR (json_extract(p.project_json, '$.production.character_asset_generation.status') = 'failed' " +
    "AND COALESCE(json_extract(p.project_json, '$.production.character_asset_generation.daily_limit_neurons'), 0) > 0 " +
    "AND (COALESCE(json_extract(p.project_json, '$.production.character_asset_generation.retryable'), 0) = 1 " +
    "OR COALESCE(json_extract(p.project_json, '$.production.character_asset_generation.last_error'), '') LIKE 'GitHub Actions character asset workflow failed%'))) " +
    "AND COALESCE(json_extract(p.project_json, '$.production.character_asset_generation.paused_at'), '') != '' " +
    "AND date(json_extract(p.project_json, '$.production.character_asset_generation.paused_at')) <= date(?) " +
    "AND json_extract(p.project_json, '$.script.status') = 'approved' " +
    "AND EXISTS (SELECT 1 FROM user_latest_projects active WHERE active.user_id = p.user_id AND active.project_id = p.project_id) " +
    "AND json_extract(p.project_json, '$.images.qc.status') IN ('passed', 'deferred') " +
    "AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.scenes')), 0) > 0 " +
    "AND NOT EXISTS (SELECT 1 FROM json_each(json_extract(p.project_json, '$.production.scenes')) AS scene " +
    "WHERE COALESCE(json_extract(scene.value, '$.drive_file_id'), '') = '' " +
    "OR COALESCE(json_extract(scene.value, '$.qc.status'), '') NOT IN ('passed', 'deferred')) " +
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
      console.log("Queued local Colab GPU recovery for legacy paused character assets", projectId, utcDay);
    } catch (error) {
      if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
        console.error("Could not queue daily character asset resume", projectId, error);
      }
    }
  }
  return { checked: (result.results || []).length, queued };
}


/**
 * Recover a Character Agent dispatch that stopped checkpointing. The retry is
 * keyed to the exact stale checkpoint, requires every approved scene image in
 * private Drive, and is serialized by the character-assets GitHub concurrency
 * group. The /render handler reuses saved assets and only requests missing parts.
 */
export async function resumeStaleCharacterAssetProjects(env, now = new Date()) {
  if (!env?.DB || !env?.TELEGRAM_WORKFLOW) return { checked: 0, queued: 0 };
  const cutoff = new Date(now.getTime() - 30 * 60 * 1000).toISOString();
  const result = await env.DB.prepare(
    "SELECT p.project_id, p.user_id, " +
    "COALESCE(json_extract(p.project_json, '$.production.character_asset_generation.updated_at'), " +
    "json_extract(p.project_json, '$.production.character_asset_generation.queued_at')) AS checkpoint_at " +
    "FROM projects p " +
    "WHERE json_extract(p.project_json, '$.production.character_asset_generation.status') IN ('queued', 'generating', 'in_progress') " +
    "AND COALESCE(json_extract(p.project_json, '$.production.character_asset_generation.updated_at'), " +
    "json_extract(p.project_json, '$.production.character_asset_generation.queued_at'), '') != '' " +
    "AND julianday(COALESCE(json_extract(p.project_json, '$.production.character_asset_generation.updated_at'), " +
    "json_extract(p.project_json, '$.production.character_asset_generation.queued_at'))) < julianday(?) " +
    "AND json_extract(p.project_json, '$.script.status') = 'approved' " +
    "AND EXISTS (SELECT 1 FROM user_latest_projects active WHERE active.user_id = p.user_id AND active.project_id = p.project_id) " +
    "AND json_extract(p.project_json, '$.images.qc.status') IN ('passed', 'deferred') " +
    "AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.scenes')), 0) > 0 " +
    "AND NOT EXISTS (SELECT 1 FROM json_each(json_extract(p.project_json, '$.production.scenes')) AS scene " +
    "WHERE COALESCE(json_extract(scene.value, '$.drive_file_id'), '') = '' " +
    "OR COALESCE(json_extract(scene.value, '$.qc.status'), '') NOT IN ('passed', 'deferred')) " +
    "AND EXISTS (SELECT 1 FROM google_drive_tokens t WHERE t.user_id = p.user_id) " +
    "AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) " +
    "ORDER BY checkpoint_at ASC LIMIT 5"
  ).bind(cutoff).all();

  let queued = 0;
  for (const row of result.results || []) {
    const projectId = String(row.project_id || "");
    const userId = Number(row.user_id);
    const checkpointAt = String(row.checkpoint_at || "");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !Number.isSafeInteger(userId) || userId <= 0 || !checkpointAt) continue;
    const checkpointKey = checkpointAt.replace(/[^A-Za-z0-9]/g, "").slice(-24);
    const update = {
      message: {
        message_id: 0,
        date: Math.floor(now.getTime() / 1000),
        from: { id: userId, is_bot: false },
        chat: { id: userId, type: "private" },
        text: "/render"
      }
    };
    const workflowId = "resume-rig-" + projectId.slice(0, 48) + "-" + checkpointKey;
    try {
      await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update } });
      queued += 1;
      console.log("Queued stale Character Agent checkpoint recovery", projectId, checkpointAt);
    } catch (error) {
      if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
        console.error("Could not queue stale Character Agent recovery", projectId, error);
      }
    }
  }
  return { checked: (result.results || []).length, queued };
}


/**
 * Resume legacy Neuron-paused canonical references immediately through the local Colab GPU queue.
 * This earlier stage intentionally does not require scene checkpoints; saved
 * private Drive references are reused and only missing assets are generated.
 */
export async function resumePausedCharacterReferenceProjects(env, now = new Date()) {
  if (!env?.DB || !env?.TELEGRAM_WORKFLOW) return { checked: 0, queued: 0 };
  const utcDay = now.toISOString().slice(0, 10);
  const result = await env.DB.prepare(
    "SELECT p.project_id, p.user_id FROM projects p " +
    "WHERE (json_extract(p.project_json, '$.production.character_references.status') = 'paused_daily_neuron_limit' " +
    "OR (json_extract(p.project_json, '$.production.character_references.status') = 'failed' " +
    "AND COALESCE(json_extract(p.project_json, '$.production.character_references.daily_limit_neurons'), 0) > 0 " +
    "AND (COALESCE(json_extract(p.project_json, '$.production.character_references.retryable'), 0) = 1 " +
    "OR COALESCE(json_extract(p.project_json, '$.production.character_references.last_error'), '') LIKE 'GitHub Actions character asset workflow failed%'))) " +
    "AND COALESCE(json_extract(p.project_json, '$.production.character_references.paused_at'), '') != '' " +
    "AND date(json_extract(p.project_json, '$.production.character_references.paused_at')) <= date(?) " +
    "AND json_extract(p.project_json, '$.script.status') = 'approved' " +
    "AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.character_bible.characters')), 0) > 0 " +
    "AND EXISTS (SELECT 1 FROM user_latest_projects active WHERE active.user_id = p.user_id AND active.project_id = p.project_id) " +
    "AND EXISTS (SELECT 1 FROM google_drive_tokens t WHERE t.user_id = p.user_id) " +
    "AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) " +
    "ORDER BY p.updated_at ASC LIMIT 5"
  ).bind(utcDay).all();

  let queued = 0;
  for (const row of result.results || []) {
    const projectId = String(row.project_id || "");
    const userId = Number(row.user_id);
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !Number.isSafeInteger(userId) || userId <= 0) continue;
    const update = {
      message: {
        message_id: 0,
        date: Math.floor(now.getTime() / 1000),
        from: { id: userId, is_bot: false },
        chat: { id: userId, type: "private" },
        text: "/render"
      }
    };
    const workflowId = "resume-character-references-" + projectId + "-" + utcDay;
    try {
      await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update } });
      queued += 1;
      console.log("Queued local Colab GPU recovery for legacy paused character references", projectId, utcDay);
    } catch (error) {
      if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
        console.error("Could not queue daily canonical reference resume", projectId, error);
      }
    }
  }
  return { checked: (result.results || []).length, queued };
}
