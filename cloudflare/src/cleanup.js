import { deletePrivateDriveProjectTemporaryAssets } from "./youtube_publishing.js";
import { releaseStudioProjectLock } from "./studio_project_lock.js";
import { requestProjectJobsCancellation } from "./studio_jobs.js";

const ACTIVE_PUBLISH_STATES = new Set(["uploading", "unknown"]);
const STUDIO_ACTION_WORKFLOWS = new Set([
  ".github/workflows/news-cpu-render.yml",
  ".github/workflows/untraced-free-render.yml",
  ".github/workflows/untraced-character-assets.yml",
  ".github/workflows/untraced-character-references.yml",
  ".github/workflows/reel_swapper.yml"
]);

async function terminateProjectWorkflowInstances(env, userId) {
  const result = { terminated: 0, already_terminal: 0, failures: [] };
  if (!env?.DB?.prepare || !env?.TELEGRAM_WORKFLOW) return result;
  const rows = await env.DB.prepare(
    "SELECT l.project_id, l.owner_id FROM production_workflow_locks l INNER JOIN projects p ON p.project_id = l.project_id WHERE p.user_id = ?"
  ).bind(String(userId)).all();
  for (const row of rows.results || []) {
    const instanceId = String(row.owner_id || "");
    if (!instanceId) continue;
    try {
      const instance = await env.TELEGRAM_WORKFLOW.get(instanceId);
      const current = await instance.status();
      if (["complete", "completed", "errored", "failed", "terminated", "cancelled", "canceled"].includes(String(current?.status || "").toLowerCase())) {
        result.already_terminal += 1;
      } else {
        await instance.terminate();
        const after = await instance.status();
        if (!["terminated", "complete", "completed", "errored", "failed", "cancelled", "canceled"].includes(String(after?.status || "").toLowerCase())) {
          throw new Error("Workflow did not confirm a terminal state.");
        }
        result.terminated += 1;
      }
      await env.DB.prepare("DELETE FROM production_workflow_locks WHERE project_id = ? AND owner_id = ?")
        .bind(String(row.project_id), instanceId).run();
    } catch (error) {
      result.failures.push({ project_id: String(row.project_id), workflow_id: instanceId, error: String(error?.message || error).slice(0, 180) });
    }
  }
  return result;
}

async function cancelStudioGitHubRuns(env, projectIds = []) {
  const result = { cancelled: 0, failures: [], skipped: false };
  const targets = [...new Set((projectIds || []).map((value) => String(value || "").trim()).filter(Boolean))];
  if (!targets.length) { result.skipped = true; return result; }
  const token = String(env?.GITHUB_ACTIONS_TOKEN || "");
  const repository = String(env?.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper");
  if (!token) { result.skipped = true; result.failures.push({ error: "GITHUB_ACTIONS_TOKEN is not configured; external Studio Actions cannot be cancelled immediately." }); return result; }
  for (const status of ["queued", "in_progress"]) {
    const url = "https://api.github.com/repos/" + repository + "/actions/runs?status=" + status + "&per_page=100";
    let response;
    try {
      response = await fetch(url, { headers: { accept: "application/vnd.github+json", authorization: "Bearer " + token, "x-github-api-version": "2022-11-28", "user-agent": "UNTRACED-Cloudflare-Worker" } });
      if (!response.ok) throw new Error("GitHub run list returned " + response.status + ": " + (await response.text()).slice(0, 160));
      const body = await response.json();
      for (const run of body.workflow_runs || []) {
        if (!STUDIO_ACTION_WORKFLOWS.has(String(run.path || ""))) continue;
        // Never cancel another user's run. Workflow run-name includes the
        // project ID; only runs tied to this cleanup's project set are targets.
        if (!studioRunMatchesProject(run, targets)) continue;
        const cancel = await fetch("https://api.github.com/repos/" + repository + "/actions/runs/" + Number(run.id) + "/cancel", {
          method: "POST", headers: { accept: "application/vnd.github+json", authorization: "Bearer " + token, "x-github-api-version": "2022-11-28", "user-agent": "UNTRACED-Cloudflare-Worker" }
        });
        if (cancel.status === 202 || cancel.status === 409) result.cancelled += 1;
        else result.failures.push({ run_id: Number(run.id), workflow: String(run.path || ""), error: "GitHub cancellation returned " + cancel.status });
      }
    } catch (error) {
      result.failures.push({ status, error: String(error?.message || error).slice(0, 220) });
    }
  }
  return result;
}


export function studioRunMatchesProject(run, projectIds = []) {
  const label = String(run?.display_title || run?.name || "");
  return (projectIds || []).some((value) => {
    const projectId = String(value || "").trim();
    return projectId && label.includes(projectId);
  });
}

function changed(result) {
  return Number(result?.meta?.changes ?? result?.meta?.rows_written ?? 0) > 0;
}

export function collectCleanupProjectIds(...groups) {
  return [...new Set(groups.flatMap((rows) => (rows || [])
    .map((row) => String(row?.project_id || "").trim())
    .filter(Boolean)))];
}

export function cleanupWizardStateKeys(userId) {
  const id = String(userId || "");
  return [
    id,
    "commentary-setup:" + id,
    "reel-swapper:char:" + id,
    "reel-swapper:voice:" + id,
    "reel-swapper:setup:" + id
  ];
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
  const wizardKeys = cleanupWizardStateKeys(userId);
  const [projects, demos, activePublishes, commentaryProjects, reelProjects, wizardStates, registryProjects] = await Promise.all([
    db.prepare("SELECT project_id, project_json FROM projects WHERE user_id = ?").bind(userId).all(),
    db.prepare("SELECT COUNT(*) AS count FROM demo_jobs WHERE chat_id = ?").bind(String(chatId)).first(),
    db.prepare("SELECT COUNT(*) AS count FROM publishing_jobs WHERE user_id = ? AND status IN ('uploading','unknown')").bind(userId).first(),
    db.prepare("SELECT COUNT(*) AS count FROM commentary_projects WHERE user_id = ?").bind(userId).first(),
    db.prepare("SELECT COUNT(*) AS count FROM reel_projects WHERE user_id = ?").bind(userId).first(),
    db.prepare("SELECT COUNT(*) AS count FROM telegram_wizard_states WHERE user_id IN (?, ?, ?, ?, ?)").bind(...wizardKeys).first(),
    db.prepare("SELECT project_id FROM studio_projects WHERE owner_user_id = ?").bind(userId).all()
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
    project_count: collectCleanupProjectIds(projectRows, commentaryProjects?.results || [], reelProjects?.results || [], registryProjects?.results || []).length,
    studio_registry_project_count: (registryProjects?.results || []).length,
    demo_job_count: Number(demos?.count || 0),
    commentary_project_count: Number(commentaryProjects?.count || 0),
    reel_project_count: Number(reelProjects?.count || 0),
    wizard_state_count: Number(wizardStates?.count || 0),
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
  }

  // Fence every project type before stopping external runners. A cancelled project
  // cannot be resumed by the D1 render poller or accept a late upload callback.
  const commentaryRows = await db.prepare("SELECT project_id FROM commentary_projects WHERE user_id = ?").bind(userId).all();
  const reelRows = await db.prepare("SELECT project_id FROM reel_projects WHERE user_id = ?").bind(userId).all();
  const registryRows = await db.prepare("SELECT project_id FROM studio_projects WHERE owner_user_id = ?").bind(userId).all();
  await db.prepare("UPDATE commentary_projects SET status = 'cancelled', stage = 'admin_cleaned', updated_at = ? WHERE user_id = ?").bind(consumedAt, userId).run();
  await db.prepare("UPDATE reel_projects SET status = 'cancelled', updated_at = ? WHERE user_id = ? AND status NOT IN ('video_approved','rejected','cancelled','failed')").bind(consumedAt, userId).run();

  const workflowCancellation = await terminateProjectWorkflowInstances(env, userId);
  const projectIds = collectCleanupProjectIds(projects.results || [], commentaryRows.results || [], reelRows.results || [], registryRows.results || []);
  const githubCancellation = await cancelStudioGitHubRuns(env, projectIds);
  for (const row of projects.results || []) {
    await requestProjectJobsCancellation(db, String(row.project_id), userId);
    await releaseStudioProjectLock(db, String(row.project_id));
  }
  for (const row of commentaryRows.results || []) {
    await requestProjectJobsCancellation(db, String(row.project_id), userId);
    await releaseStudioProjectLock(db, String(row.project_id));
  }
  for (const row of reelRows.results || []) {
    await requestProjectJobsCancellation(db, String(row.project_id), userId);
    await releaseStudioProjectLock(db, String(row.project_id));
  }

  // Delete project-specific outputs from both the private Drive root and
  // CHAR_PRATIK subfolder. Reusable reference/rig/manifest assets are excluded.
  for (const projectId of projectIds) {
    try {
      const driveResult = await deletePrivateDriveProjectTemporaryAssets(env, userId, projectId);
      driveFilesDeleted += Number(driveResult.deleted || 0);
    } catch (error) {
      driveCleanupFailures.push({ project_id: projectId, error: String(error?.message || error).slice(0, 220) });
    }
  }

  await db.prepare("DELETE FROM callback_refs WHERE project_id IN (SELECT project_id FROM projects WHERE user_id = ?)").bind(userId).run();
  await db.prepare("DELETE FROM scene_prompt_claims WHERE project_id IN (SELECT project_id FROM projects WHERE user_id = ?)").bind(userId).run();
  await db.prepare("DELETE FROM comfyui_scene_jobs WHERE user_id = ?").bind(userId).run();
  await db.prepare("DELETE FROM comfyui_character_jobs WHERE user_id = ?").bind(userId).run();
  // Commentary setup state uses a namespaced key, not the raw Telegram user ID.
  // Clear both keys so abandoned /news and /deep setup wizards cannot survive /clean.
  await db.prepare("DELETE FROM telegram_wizard_states WHERE user_id IN (?, ?, ?, ?, ?)").bind(...cleanupWizardStateKeys(userId)).run();
  await db.prepare("DELETE FROM publishing_jobs WHERE user_id = ? AND status NOT IN ('uploading','unknown','published')").bind(userId).run();
  await db.prepare("DELETE FROM demo_jobs WHERE chat_id = ?").bind(String(chatId)).run();
  await db.prepare("DELETE FROM commentary_projects WHERE user_id = ?").bind(userId).run();
  await db.prepare("DELETE FROM reel_projects WHERE user_id = ?").bind(userId).run();
  // Remove the unified registry and job/event history for this user's cleared
  // projects only after their cancellation requests have been recorded.
  for (const projectId of projectIds) {
    await db.prepare("DELETE FROM studio_project_events WHERE project_id = ?").bind(projectId).run();
    await db.prepare("DELETE FROM studio_jobs WHERE project_id = ? AND owner_user_id = ?").bind(projectId, userId).run();
    await db.prepare("DELETE FROM studio_projects WHERE project_id = ? AND owner_user_id = ?").bind(projectId, userId).run();
  }
  await db.prepare("DELETE FROM user_latest_projects WHERE user_id = ?").bind(userId).run();
  await db.prepare("DELETE FROM cleanup_confirmations WHERE expires_at <= ? OR consumed_at IS NOT NULL").bind(consumedAt).run();
  return {
    confirmed: true,
    projects_cleared: (projects.results || []).length,
    commentary_projects_cleared: (commentaryRows.results || []).length,
    reusable_character_asset_sets_preserved: preservedAssets,
    temporary_drive_files_deleted: driveFilesDeleted,
    drive_cleanup_failures: driveCleanupFailures,
    reel_projects_cleared: (reelRows.results || []).length,
    durable_workflows_terminated: workflowCancellation.terminated,
    durable_workflows_already_terminal: workflowCancellation.already_terminal,
    durable_workflow_cancel_failures: workflowCancellation.failures,
    github_studio_runs_cancelled: githubCancellation.cancelled,
    github_studio_cancel_failures: githubCancellation.failures,
    uncertain_or_inflight_publish_records_preserved: true
  };
}
