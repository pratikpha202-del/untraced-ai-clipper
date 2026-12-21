import { TelegramUpdateWorkflow } from "./workflow.js";
import { handleNewsAssetUpload, handleNewsRenderStatus } from "./news_upload.js";
import { deriveRenderUploadToken, getPrivateDriveAccessToken } from "./youtube_publishing.js";
import { finishCurrentStudioProjectJob } from "./studio_jobs.js";
import { providerOrder, isProviderConfigured } from "./ai.js";
import { buildImageQcResumeWorkflowId } from "./production.js";
import { handleYoutubeOAuthCallback } from "./youtube_oauth.js";
import { handleYoutubePublishOAuthCallback, handleGoogleDriveOAuthCallback, handleRenderAssetUpload, handleReelAssetUpload, handleRenderDialogueAudioUpload, handleRenderDialogueAudioDownload, downloadPrivateDriveImage, isApprovedYoutubeAutoPublishReady } from "./youtube_publishing.js";
import { handleMetaOAuthCallback } from "./meta_oauth.js";
import { handleLegalPage } from "./legal.js";
import { processTelegramUpdate, sendTelegramText, dispatchApprovedRender, runDailyIndiaTrendScan } from "./telegram.js";
import { handleCharacterAssetGenerationRequest } from "./character_asset_generation.js";
import { resumePausedCharacterAssetProjects, resumeStaleCharacterAssetProjects, resumePausedCharacterReferenceProjects } from "./character_asset_recovery.js";
import { handleCharacterRigVisualQcRequest } from "./character_asset_qc.js";
import { handleCharacterAssetUpload, handleCharacterAssetDownload, handleCharacterAssetStageEvent, handleSceneImageDownload } from "./character_asset_storage.js";
import { handleCharacterLibraryResolve } from "./character_library.js";
import { handleAnimationCheckpoint } from "./animation_checkpoint.js";
import { createOrInspectWorkflow, inspectAndReleaseTerminalWorkflowLock } from "./workflow_recovery.js";
import { classifyImageRecoveryStatus } from "./image_recovery_supervisor.js";
import { getOrCreateFlowBrowserSession } from "./flow_browser_session.js";
import { releaseStudioProjectLock } from "./studio_project_lock.js";
import { handleRenderVoiceReferenceDownload } from "./voice_reference_storage.js";
export { TelegramUpdateWorkflow };

async function hasAvailableFreeTextProvider(env) {
  const configured = providerOrder(env).filter((provider) => isProviderConfigured(env, provider));
  if (!configured.length) return false;
  for (const provider of configured) {
    const row = await env.DB.prepare("SELECT cooldown_until FROM ai_provider_health WHERE provider = ?").bind(provider).first();
    if (!row?.cooldown_until || Date.parse(row.cooldown_until) <= Date.now()) return true;
  }
  return false;
}

async function webhookSecret(token) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}
export default {
  async scheduled(controller, env, ctx) {
    if (!env.DB) return;

    // Daily India trend scan runs after 06:00 IST. D1 lease prevents overlapping
    // cron ticks and retries failed/abandoned runs without duplicating completed days.
    try {
      const scheduledAt = new Date(controller.scheduledTime || Date.now());
      const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
        timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", hourCycle: "h23"
      }).formatToParts(scheduledAt).map((part) => [part.type, part.value]));
      const dayKey = parts.year + "-" + parts.month + "-" + parts.day;
      if (Number(parts.hour) >= 6) {
        const existing = await env.DB.prepare(
          "SELECT run_id, status, updated_at FROM daily_trend_runs WHERE day_key = ?"
        ).bind(dayKey).first();
        const ageMs = existing?.updated_at ? Date.now() - Date.parse(existing.updated_at) : Infinity;
        const retryable = existing?.status === "failed" && ageMs >= 15 * 60 * 1000;
        const abandoned = existing?.status === "running" && ageMs >= 30 * 60 * 1000;
        if (!existing || retryable || abandoned) {
          const runId = crypto.randomUUID();
          const nowIso = new Date().toISOString();
          if (!existing) {
            await env.DB.prepare(
              "INSERT OR IGNORE INTO daily_trend_runs (day_key, run_id, status, started_at, updated_at) VALUES (?, ?, 'running', ?, ?)"
            ).bind(dayKey, runId, nowIso, nowIso).run();
          } else {
            await env.DB.prepare(
              "UPDATE daily_trend_runs SET run_id = ?, status = 'running', started_at = ?, updated_at = ?, error = NULL WHERE day_key = ? AND run_id = ? AND status = ?"
            ).bind(runId, nowIso, nowIso, dayKey, existing.run_id, existing.status).run();
          }
          const claim = await env.DB.prepare(
            "SELECT run_id FROM daily_trend_runs WHERE day_key = ?"
          ).bind(dayKey).first();
          if (claim?.run_id === runId) {
            ctx.waitUntil((async () => {
              try {
                const result = await runDailyIndiaTrendScan(env, dayKey);
                await env.DB.prepare(
                  "UPDATE daily_trend_runs SET status = 'complete', topic_count = ?, script_count = ?, updated_at = ?, error = NULL WHERE day_key = ? AND run_id = ?"
                ).bind(Number(result.scanned || 0), Number(result.scripts || 0), new Date().toISOString(), dayKey, runId).run();
              } catch (error) {
                console.error("Daily India trend scan failed", error);
                await env.DB.prepare(
                  "UPDATE daily_trend_runs SET status = 'failed', updated_at = ?, error = ? WHERE day_key = ? AND run_id = ?"
                ).bind(new Date().toISOString(), String(error?.message || error).slice(0, 500), dayKey, runId).run();
              }
            })());
          }
        }
      }
    } catch (error) {
      console.error("Daily India trend scheduler could not claim its run", error);
    }

    if (!env.TELEGRAM_WORKFLOW) return;

    // AI Production Supervisor: recover interrupted approved production packs.
    // Retries are bounded and reuse the saved character bible, scene prompts,
    // approved script and narration. No publishing or approval state is changed.
    const staleProduction = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref, p.status, COALESCE(json_extract(p.project_json, '$.production_retry_count'), json_extract(p.project_json, '$.supervisor.retry_count'), 0) AS retry_count FROM projects p WHERE p.status IN ('production_pack_generating', 'production_pack_failed') AND json_extract(p.project_json, '$.script.status') = 'approved' AND julianday(p.updated_at) < julianday('now', CASE WHEN p.status = 'production_pack_generating' THEN '-12 minutes' ELSE '-5 minutes' END) AND COALESCE(json_extract(p.project_json, '$.production_retry_count'), json_extract(p.project_json, '$.supervisor.retry_count'), 0) < 2 AND COALESCE(json_extract(p.project_json, '$.production.scene_status'), '') != 'generating' AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) ORDER BY p.updated_at ASC LIMIT 5"
    ).all();
    for (const row of staleProduction.results || []) {
      if (!row.ref) continue;
      // Do not spend the supervisor retry budget while every configured free
      // text provider is still cooling down. The next scheduled tick will
      // resume this same checkpoint once at least one provider is available.
      if (!(await hasAvailableFreeTextProvider(env))) continue;
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        auto_supervisor_resume: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      const bucket = Math.floor(Date.now() / 900000);
      const workflowId = "supervisor-recover-" + row.project_id + "-" + bucket;
      let queuedOrAlreadyQueued = false;
      try {
        await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update } });
        queuedOrAlreadyQueued = true;
      } catch (error) {
        // A duplicate means this exact deterministic workflow ID is already queued.
        // Count it once, but never consume retry budget for a genuine queue failure.
        if (/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          queuedOrAlreadyQueued = true;
        } else {
          console.error("AI Production Supervisor could not queue recovery", row.project_id, error);
        }
      }
      if (queuedOrAlreadyQueued) {
        const retryAt = new Date().toISOString();
        // Compare-and-set protects against overlapping scheduled ticks: only one
        // tick can increment the retry count observed in its SELECT snapshot.
        await env.DB.prepare(
          "UPDATE projects SET project_json = json_set(project_json, '$.production_retry_count', COALESCE(json_extract(project_json, '$.production_retry_count'), json_extract(project_json, '$.supervisor.retry_count'), 0) + 1, '$.last_production_retry_at', ?, '$.last_production_detected_status', ?), updated_at = ? WHERE project_id = ? AND status = ? AND COALESCE(json_extract(project_json, '$.production_retry_count'), json_extract(project_json, '$.supervisor.retry_count'), 0) = ? AND json_extract(project_json, '$.script.status') = 'approved'"
        ).bind(retryAt, row.status, retryAt, row.project_id, row.status, Number(row.retry_count || 0)).run();
      }
    }
    // Narration/TTS recovery is independent of text-provider cooldowns. Retry only
    // the failed voice checkpoint, then let the scene supervisor continue downstream.
    const staleNarration = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref, p.updated_at AS checkpoint_updated_at, COALESCE(json_extract(p.project_json, '$.narration_retry_count'), 0) AS retry_count FROM projects p WHERE p.status IN ('voice_failed', 'voice_generating') AND json_extract(p.project_json, '$.script.status') = 'approved' AND lower(COALESCE(json_extract(p.project_json, '$.last_production_error.stage'), '')) LIKE '%narration audio generation%' AND julianday(p.updated_at) < julianday('now', '-2 minutes') AND COALESCE(json_extract(p.project_json, '$.narration_retry_count'), 0) < 8 AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) ORDER BY p.updated_at ASC LIMIT 5"
    ).all();
    for (const row of staleNarration.results || []) {
      if (!row.ref) continue;
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        auto_narration_resume: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      const bucket = Math.floor(Date.now() / 120000);
      let queuedOrAlreadyQueued = false;
      try {
        await env.TELEGRAM_WORKFLOW.create({
          id: "resume-narration-" + row.project_id + "-" + bucket,
          params: { update }
        });
        queuedOrAlreadyQueued = true;
      } catch (error) {
        if (/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          queuedOrAlreadyQueued = true;
        } else {
          console.error("Could not resume stale narration generation", row.project_id, error);
        }
      }
      if (queuedOrAlreadyQueued) {
        const retryAt = new Date().toISOString();
        await env.DB.prepare(
          "UPDATE projects SET project_json = json_set(project_json, '$.narration_retry_count', COALESCE(json_extract(project_json, '$.narration_retry_count'), 0) + 1, '$.last_narration_retry_at', ?), updated_at = ? WHERE project_id = ? AND status IN ('voice_failed', 'voice_generating') AND updated_at = ? AND COALESCE(json_extract(project_json, '$.narration_retry_count'), 0) = ?"
        ).bind(retryAt, retryAt, row.project_id, row.checkpoint_updated_at, Number(row.retry_count || 0)).run();
      }
    }
    // Scene prompt recovery is separate from Character Bible recovery. Never let
    // a slow scene be mistaken for an incomplete character pack or run two scene
    // workflows concurrently. The per-project lease is the final admission guard.
    const staleScenes = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, p.updated_at AS checkpoint_updated_at, (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref, p.status, COALESCE(json_extract(p.project_json, '$.scene_retry_count'), 0) AS retry_count FROM projects p WHERE p.status IN ('voice_ready', 'scene_generating', 'production_pack_generating', 'production_pack_failed') AND json_extract(p.project_json, '$.script.status') = 'approved' AND (COALESCE(json_extract(p.project_json, '$.production.scene_status'), '') != 'ready' OR COALESCE(json_array_length(json_extract(p.project_json, '$.production.scenes')), 0) < COALESCE(json_extract(p.project_json, '$.production.target_scene_count'), 0)) AND julianday(p.updated_at) < julianday('now', '-8 minutes') AND COALESCE(json_extract(p.project_json, '$.scene_retry_count'), 0) < 12 AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) ORDER BY p.updated_at ASC LIMIT 5"
    ).all();
    for (const row of staleScenes.results || []) {
      if (!row.ref) continue;
      // Provider cooldowns are not project failures. Wait for at least one configured
      // free provider to become eligible before queuing a scene retry or consuming budget.
      if (!(await hasAvailableFreeTextProvider(env))) continue;
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        auto_scene_resume: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      const bucket = Math.floor(Date.now() / 480000);
      let queuedOrAlreadyQueued = false;
      try {
        await env.TELEGRAM_WORKFLOW.create({ id: "resume-scenes-" + row.project_id + "-" + bucket, params: { update } });
        queuedOrAlreadyQueued = true;
      } catch (error) {
        if (/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          queuedOrAlreadyQueued = true;
        } else {
          console.error("Could not resume stale scene generation", row.project_id, error);
        }
      }
      if (queuedOrAlreadyQueued) {
        const retryAt = new Date().toISOString();
        await env.DB.prepare(
          "UPDATE projects SET project_json = json_set(project_json, '$.scene_retry_count', COALESCE(json_extract(project_json, '$.scene_retry_count'), 0) + 1, '$.last_scene_retry_at', ?), updated_at = ? WHERE project_id = ? AND status = ? AND updated_at = ? AND COALESCE(json_extract(project_json, '$.scene_retry_count'), 0) = ? AND (COALESCE(json_extract(project_json, '$.production.scene_status'), '') != 'ready' OR COALESCE(json_array_length(json_extract(project_json, '$.production.scenes')), 0) < COALESCE(json_extract(project_json, '$.production.target_scene_count'), 0))"
        ).bind(retryAt, retryAt, row.project_id, row.status, row.checkpoint_updated_at, Number(row.retry_count || 0)).run();
      }
    }
    const result = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, c.ref FROM projects p JOIN callback_refs c ON c.project_id = p.project_id WHERE p.status = 'script_approved' AND julianday(p.updated_at) < julianday('now', '-2 minutes') AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) ORDER BY p.updated_at ASC LIMIT 10"
    ).all();
    for (const row of result.results || []) {
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      try {
        await env.TELEGRAM_WORKFLOW.create({ id: "approved-" + row.project_id, params: { update } });
      } catch (error) {
        if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          console.error("Could not resume approved project", row.project_id, error);
        }
      }
    }
    // Resume projects whose narration and scene prompts are already ready but whose
    // Flow/image stages were never started (for example, after an interrupted approval workflow).
    const readyPacks = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref FROM projects p WHERE p.status IN ('voice_ready', 'production_pack_ready', 'flow_assets_pending') AND json_extract(p.project_json, '$.script.status') = 'approved' AND json_extract(p.project_json, '$.voice.status') = 'ready' AND COALESCE(json_extract(p.project_json, '$.production.scene_status'), '') = 'ready' AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.scenes')), 0) >= COALESCE(json_extract(p.project_json, '$.production.target_scene_count'), 1) AND julianday(p.updated_at) < julianday('now', '-2 minutes') AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) ORDER BY p.updated_at ASC LIMIT 10"
    ).all();
    for (const row of readyPacks.results || []) {
      if (!row.ref) continue;
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        auto_pack_resume: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      try {
        const bucket = Math.floor(Date.now() / 300000);
        await env.TELEGRAM_WORKFLOW.create({ id: "resume-pack-" + row.project_id + "-" + bucket, params: { update } });
      } catch (error) {
        if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          console.error("Could not resume ready production pack", row.project_id, error);
        }
      }
    }
    // Recover interrupted image generation quickly when the immediate checkpoint continuation could not be queued.
    // The one-minute stale threshold is safe because the per-project production lease blocks overlap with healthy workflows.
    const stalledImages = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, p.updated_at AS checkpoint_updated_at, json_extract(p.project_json, '$.images.status') AS image_status, (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref, (SELECT l.owner_id FROM production_workflow_locks l WHERE l.project_id = p.project_id) AS lock_owner_id, (SELECT l.lease_expires_at FROM production_workflow_locks l WHERE l.project_id = p.project_id) AS lock_expires_at FROM projects p WHERE p.status = 'images_generating' AND julianday(p.updated_at) < julianday('now', '-1 minute') ORDER BY p.updated_at ASC LIMIT 10"
    ).all();
    for (const row of stalledImages.results || []) {
      const checkedAt = new Date().toISOString();
      const imageStatus = String(row.image_status || "missing");
      const classification = classifyImageRecoveryStatus(imageStatus, row.checkpoint_updated_at, checkedAt);
      const eligible = classification.eligible;
      let decision = classification.decision;
      let reason = classification.reason;
      let lockState = { recover: false, reason: "not_checked" };
      let workflowId = "";
      let queueStatus = "not_attempted";
      let recoveryError = "";
      if (eligible && row.ref) {
        lockState = await inspectAndReleaseTerminalWorkflowLock(env.DB, env.TELEGRAM_WORKFLOW, row.project_id);
        if (!lockState.recover) {
          decision = "deferred_active_or_unknown_workflow";
          reason = lockState.reason;
          queueStatus = "blocked_by_lock";
        } else {
          const userId = String(row.user_id);
          const update = {
            auto_approved_project: true,
            auto_image_resume: true,
            callback_query: {
              from: { id: Number(userId) },
              message: { chat: { id: Number(userId) } },
              data: "approve:" + row.ref
            }
          };
          const bucket = Math.floor(Date.now() / 60000);
          workflowId = "resume-images-" + row.project_id + "-" + bucket;
          try {
            const queued = await createOrInspectWorkflow(env.TELEGRAM_WORKFLOW, workflowId, update);
            queueStatus = queued.queued ? (queued.created ? "created" : "already_active") : "not_queued";
            if (queued.queued) {
              decision = "recovery_workflow_queued";
              reason = "workflow_" + String(queued.status || "queued").toLowerCase();
            } else {
              decision = "recovery_workflow_not_queued";
              reason = "workflow_" + String(queued.status || "unknown").toLowerCase();
              recoveryError = String(queued.error || "");
            }
          } catch (error) {
            queueStatus = "queue_error";
            decision = "recovery_queue_failed";
            reason = "workflow_create_failed";
            recoveryError = String(error?.message || error).slice(0, 500);
          }
        }
      } else if (eligible && !row.ref) {
        decision = "blocked_missing_callback";
        reason = "approval_callback_reference_missing";
      }
      const audit = {
        checked_at: checkedAt,
        image_status: imageStatus,
        project_checkpoint_updated_at: row.checkpoint_updated_at || "",
        decision, reason,
        lock_owner_id: lockState.owner_id || row.lock_owner_id || "",
        lock_status: lockState.status || "",
        lock_expires_at: row.lock_expires_at || "",
        lock_decision: lockState.reason || "not_checked",
        workflow_id: workflowId,
        queue_status: queueStatus,
        error: recoveryError
      };
      await env.DB.prepare(
        "UPDATE projects SET project_json = json_set(project_json, '$.supervisor.image_recovery', json(?)) WHERE project_id = ? AND status = 'images_generating'"
      ).bind(JSON.stringify(audit), row.project_id).run();
      if (decision !== "recovery_workflow_queued" && decision !== "waiting_for_manual_flow_assets" &&
          decision !== "waiting_for_daily_quota_reset") {
        console.warn("Image Supervisor decision", row.project_id, audit);
      }
    }
    // Resume character rig generation once the free Workers AI Neuron day has reset.
    // One synthetic /render workflow per project per UTC day reuses all saved Drive assets.
    try {
      await resumePausedCharacterAssetProjects(env, new Date());
    } catch (error) {
      console.error("Could not inspect daily character asset resumes", error);
    }
    // Recover a stale queued/generating Character Agent only after 30 minutes
    // without a checkpoint, with all 69-style scene checkpoints still QC-passed
    // in private Drive and no live production lease.
    try {
      await resumeStaleCharacterAssetProjects(env, new Date());
    } catch (error) {
      console.error("Could not inspect stale character asset checkpoints", error);
    }
    // Canonical references are generated before scene images; recover their daily
    // quota pause independently of the later rig-assets stage.
    try {
      await resumePausedCharacterReferenceProjects(env, new Date());
    } catch (error) {
      console.error("Could not inspect daily canonical character reference resumes", error);
    }

    // Recover stale QC for images stored in either private Drive or Telegram.
    // The scene worker prefers Drive, then Telegram; a provider timeout retries the
    // same bytes, while an actual QC rejection enters bounded scene-only correction.
    // Require a stale project checkpoint to avoid competing with a live workflow.
    // Manual-review scenes are deliberately excluded from automatic retries.
    const pendingImageQcRetries = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, p.updated_at AS checkpoint_updated_at, (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref FROM projects p WHERE p.status = 'images_generating' AND json_extract(p.project_json, '$.images.status') = 'generating' AND julianday(p.updated_at) < julianday('now', '-1 minute') AND EXISTS (SELECT 1 FROM json_each(json_extract(p.project_json, '$.production.scenes')) AS scene WHERE (COALESCE(json_extract(scene.value, '$.drive_file_id'), '') != '' OR COALESCE(json_extract(scene.value, '$.image_file_id'), '') != '' OR COALESCE(json_extract(scene.value, '$.source_image_checkpoint.drive_file_id'), '') != '' OR COALESCE(json_extract(scene.value, '$.source_image_checkpoint.image_file_id'), '') != '') AND COALESCE(json_extract(scene.value, '$.qc.status'), 'pending') IN ('pending', 'retry_pending', 'rejected', 'source_unusable') AND (json_extract(scene.value, '$.qc.checked_at') IS NULL OR julianday(json_extract(scene.value, '$.qc.checked_at')) < julianday('now', '-10 minutes'))) AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) ORDER BY p.updated_at ASC LIMIT 10"
    ).all();
    for (const row of pendingImageQcRetries.results || []) {
      if (!row.ref) continue;
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        auto_image_resume: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      // Tie recovery to the persisted checkpoint. A later failed retry saves a new
      // updated_at value and therefore gets a fresh ID without overlapping this checkpoint.
      try {
        await env.TELEGRAM_WORKFLOW.create({
          id: buildImageQcResumeWorkflowId(row.project_id, row.checkpoint_updated_at),
          params: { update }
        });
      } catch (error) {
        if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          console.error("Could not resume stale image QC", row.project_id, error);
        }
      }
    }
    // Resume rejected outputs whose source images still have pending QC/Drive migration.
    // A rejected render may leave the project in video_rejected even though the image
    // stage never completed. Do not steal a pending user revision-feedback conversation.
    // The workflow reuses the existing image_file_id checkpoints and the Image Quality
    // Supervisor; it never resets the production pack or generates replacement images
    // unless QC actually rejects a source image.
    const rejectedImageQc = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref FROM projects p WHERE p.status = 'video_rejected' AND json_extract(p.project_json, '$.script.status') = 'approved' AND COALESCE(json_extract(p.project_json, '$.render.feedback_request.status'), '') != 'awaiting_text' AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.scenes')), 0) > 0 AND EXISTS (SELECT 1 FROM json_each(json_extract(p.project_json, '$.production.scenes')) AS scene WHERE (COALESCE(json_extract(scene.value, '$.image_file_id'), '') != '' OR COALESCE(json_extract(scene.value, '$.drive_file_id'), '') != '') AND (COALESCE(json_extract(scene.value, '$.drive_file_id'), '') = '' OR COALESCE(json_extract(scene.value, '$.qc.status'), '') != 'passed')) AND julianday(p.updated_at) < julianday('now', '-5 minutes') AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) ORDER BY p.updated_at ASC LIMIT 5"
    ).all();
    for (const row of rejectedImageQc.results || []) {
      if (!row.ref) continue;
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        auto_image_resume: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      // One deterministic workflow per 45-minute window prevents overlapping cron ticks
      // from enqueueing duplicate QC runs for the same rejected project.
      const bucket = Math.floor(Date.now() / 2700000);
      try {
        await env.TELEGRAM_WORKFLOW.create({
          id: "resume-rejected-image-qc-" + row.project_id + "-" + bucket,
          params: { update }
        });
      } catch (error) {
        if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          console.error("Could not resume rejected project's pending image QC", row.project_id, error);
        }
      }
    }
    // Repair legacy images_ready projects whose narration was sent to Telegram
    // without persisting the Telegram audio file_id required by the free render runner.
    const missingVoiceFiles = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref FROM projects p WHERE p.status = 'images_ready' AND json_extract(p.project_json, '$.script.status') = 'approved' AND (json_extract(p.project_json, '$.voice.file_id') IS NULL OR json_extract(p.project_json, '$.voice.file_id') = '') AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.scenes')), 0) > 0 AND julianday(p.updated_at) < julianday('now', '-2 minutes') AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) ORDER BY p.updated_at ASC LIMIT 5"
    ).all();
    for (const row of missingVoiceFiles.results || []) {
      if (!row.ref) continue;
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        auto_image_resume: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      try {
        const bucket = Math.floor(Date.now() / 300000);
        await env.TELEGRAM_WORKFLOW.create({ id: "repair-voice-file-" + row.project_id + "-" + bucket, params: { update } });
      } catch (error) {
        if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          console.error("Could not repair missing narration file ID", row.project_id, error);
        }
      }
    }

    // Master Manager: recover the false-positive awaiting-video state when no
    // render runner accepted the job. Reuses all persisted assets, is lock-aware,
    // rate-limited, and bounded to four attempts. Never auto-publishes.
    const staleUnqueuedRenders = await env.DB.prepare(
      "SELECT p.project_id, p.user_id, p.updated_at AS checkpoint_updated_at, " +
      "(SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id ORDER BY c.created_at DESC LIMIT 1) AS ref, " +
      "COALESCE(json_extract(p.project_json, '$.render_recovery_retry_count'), 0) AS retry_count, " +
      "json_extract(p.project_json, '$.last_render_recovery_at') AS last_attempt_at " +
      "FROM projects p WHERE p.status = 'awaiting_video_approval' " +
      "AND COALESCE(json_extract(p.project_json, '$.render.status'), '') NOT IN ('queued', 'running', 'completed') " +
      "AND json_extract(p.project_json, '$.script.status') = 'approved' " +
      "AND julianday(p.updated_at) < julianday('now', '-2 minutes') " +
      "AND COALESCE(json_extract(p.project_json, '$.render_recovery_retry_count'), 0) < 4 " +
      "AND (json_extract(p.project_json, '$.last_render_recovery_at') IS NULL OR julianday(json_extract(p.project_json, '$.last_render_recovery_at')) < julianday('now', '-5 minutes')) " +
      "AND NOT EXISTS (SELECT 1 FROM production_workflow_locks l WHERE l.project_id = p.project_id AND julianday(l.lease_expires_at) > julianday('now')) " +
      "ORDER BY p.updated_at ASC LIMIT 5"
    ).all();
    for (const row of staleUnqueuedRenders.results || []) {
      if (!row.ref) {
        console.warn("Master Manager cannot recover stale render: missing approval callback", row.project_id);
        continue;
      }
      const userId = String(row.user_id);
      const update = {
        auto_approved_project: true,
        auto_render_recovery: true,
        callback_query: {
          from: { id: Number(userId) },
          message: { chat: { id: Number(userId) } },
          data: "approve:" + row.ref
        }
      };
      const bucket = Math.floor(Date.now() / 300000);
      const workflowId = "manager-render-recovery-" + row.project_id + "-" + bucket;
      try {
        const queued = await createOrInspectWorkflow(env.TELEGRAM_WORKFLOW, workflowId, update);
        if (!queued.queued) {
          console.warn("Master Manager render recovery was not queued", row.project_id, queued);
          continue;
        }
        const attemptedAt = new Date().toISOString();
        await env.DB.prepare(
          "UPDATE projects SET project_json = json_set(project_json, '$.render_recovery_retry_count', COALESCE(json_extract(project_json, '$.render_recovery_retry_count'), 0) + 1, '$.last_render_recovery_at', ?, '$.last_render_recovery_workflow_id', ?), updated_at = ? " +
          "WHERE project_id = ? AND status = 'awaiting_video_approval' AND updated_at = ? " +
          "AND COALESCE(json_extract(project_json, '$.render_recovery_retry_count'), 0) = ?"
        ).bind(attemptedAt, workflowId, attemptedAt, row.project_id, row.checkpoint_updated_at, Number(row.retry_count || 0)).run();
        console.log("Master Manager queued stale render recovery", {
          project_id: row.project_id, workflow_id: workflowId,
          attempt: Number(row.retry_count || 0) + 1, status: queued.status
        });
      } catch (error) {
        console.error("Master Manager could not queue stale render recovery", row.project_id,
          String(error?.message || error).slice(0, 300));
      }
    }
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    const legalResponse = handleLegalPage(request);
    if (legalResponse) return legalResponse;
    if (request.method === "GET" && url.pathname === "/oauth/meta/callback") { const response = await handleMetaOAuthCallback(request, env); return response || new Response("Invalid or expired Meta OAuth state", { status: 400 }); }
    if (request.method === "GET" && url.pathname === "/oauth/youtube/callback") {
      const publishingResponse = await handleYoutubePublishOAuthCallback(request, env);
      if (publishingResponse) return publishingResponse;
      const driveResponse = await handleGoogleDriveOAuthCallback(request, env);
      if (driveResponse) return driveResponse;
      return handleYoutubeOAuthCallback(request, env);
    }
    if (request.method === "POST" && url.pathname === "/internal/animation-checkpoint") return handleAnimationCheckpoint(request, env);
    if (request.method === "POST" && url.pathname === "/internal/generate-character-asset") return handleCharacterAssetGenerationRequest(request, env);
    if (request.method === "POST" && url.pathname === "/internal/inspect-character-rig") return handleCharacterRigVisualQcRequest(request, env);
    if (url.pathname === "/internal/character-library/resolve") return handleCharacterLibraryResolve(request, env);
    if (url.pathname === "/internal/character-asset") return handleCharacterAssetUpload(request, env);
    if (url.pathname === "/render-character-asset") return handleCharacterAssetDownload(request, env);
    if (url.pathname === "/render-scene-image") return handleSceneImageDownload(request, env);
    if (url.pathname === "/internal/character-asset-event") {
      const response = await handleCharacterAssetStageEvent(request, env);
      if (!response.ok) return response;
      const eventBody = await response.clone().json().catch(() => ({}));
      if (eventBody.status === "ready" && eventBody.project_id) {
        let notifyChatId = 0;
        try {
          const row = await env.DB.prepare(
            "SELECT user_id, project_json FROM projects WHERE project_id = ?"
          ).bind(String(eventBody.project_id)).first();
          if (row?.project_json) {
            const project = JSON.parse(row.project_json);
            if (String(project.owner_user_id || "") !== String(row.user_id || "")) {
              throw new Error("Project owner mismatch during automatic render continuation.");
            }
            notifyChatId = Number(project.telegram_status?.chat_id || row.user_id);
            const autoStatus = String(project.production?.animation_auto_authoring?.status || "");
            const autoEnabled = project.production?.animation_auto_authoring?.enabled === true;
            const alreadyRendering = (autoEnabled && ["queued", "running", "completed"].includes(autoStatus))
              || ["awaiting_video_approval", "video_approved"].includes(String(project.status || ""));
            if (!alreadyRendering) {
              const callbackRef = await env.DB.prepare(
                "SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1"
              ).bind(String(eventBody.project_id)).first();
              if (callbackRef?.ref) {
                const update = {
                  callback_query: {
                    data: "approve:" + String(callbackRef.ref),
                    from: { id: Number(row.user_id) },
                    message: { chat: { id: notifyChatId }, message_id: Number(project.telegram_status?.message_id || 0) }
                  }
                };
                const dispatch = await dispatchApprovedRender(env, update);
                console.log("Character rig completion triggered render continuation", {
                  project_id: eventBody.project_id,
                  dispatched: dispatch?.dispatched === true,
                  skipped: dispatch?.skipped === true,
                  reason: dispatch?.reason || null
                });
              } else {
                console.warn("Character rigs are ready but no approval callback reference exists for automatic render continuation.");
                if (notifyChatId) {
                  try {
                    await sendTelegramText(env, notifyChatId,
                      "🟠 Character rigs are ready, but the saved approval callback reference is missing. Private Drive checkpoints are safe; send /render to continue.");
                  } catch (notifyError) {
                    console.warn("Could not notify about missing render callback reference", String(notifyError?.message || notifyError).slice(0, 200));
                  }
                }
              }
            }
          }
        } catch (error) {
          console.error("Automatic render continuation after character rig completion failed", String(error?.message || error).slice(0, 300));
          if (notifyChatId) {
            try {
              await sendTelegramText(env, notifyChatId,
                "🟠 Character rigs are ready, but automatic render continuation failed. Private Drive checkpoints are preserved; send /render to resume. Reason: " + String(error?.message || error).slice(0, 250));
            } catch (notifyError) {
              console.warn("Could not notify about automatic render continuation failure", String(notifyError?.message || notifyError).slice(0, 200));
            }
          }
        }
      }
      return response;
    }
    if (request.method === "POST" && url.pathname === "/internal/auto-publish") {
      const expected = await deriveRenderUploadToken(env);
      const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
      if (!expected || !supplied || supplied !== expected) return Response.json({ error: "unauthorized" }, { status: 401 });
      if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503 });
      let body; try { body = await request.json(); } catch { return Response.json({ error: "invalid_json" }, { status: 400 }); }
      const projectId = String(body?.project_id || ""); const userId = String(body?.user_id || "");
      if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\d{0,19}$/.test(userId)) return Response.json({ error: "invalid_project_or_user" }, { status: 400 });
      const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
      if (!row || String(row.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403 });
      let project; try { project = JSON.parse(row.project_json); } catch { return Response.json({ error: "invalid_project_data" }, { status: 409 }); }
      if (!isApprovedYoutubeAutoPublishReady(project)) return Response.json({ error: "project_not_fully_approved_or_repaired" }, { status: 409 });
      const youtube = await env.DB.prepare("SELECT user_id FROM youtube_publish_tokens WHERE user_id = ?").bind(userId).first();
      const drive = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(userId).first();
      const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(projectId).first();
      if (!youtube || !drive || !refRow?.ref) return Response.json({ error: "publishing_connection_or_reference_missing" }, { status: 409 });
      if (!env.TELEGRAM_BOT_TOKEN) return Response.json({ error: "telegram_unavailable" }, { status: 503 });
      const notice = await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/sendMessage", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          chat_id: Number(userId),
          text: "✅ Approved video files and metadata are ready. No upload has started. Review the final publishing details and explicitly approve publishing:",
          reply_markup: { inline_keyboard: [[{ text: "APPROVE PUBLISH", callback_data: "publish_confirm:" + refRow.ref }]] }
        })
      });
      const noticeBody = await notice.json().catch(() => ({}));
      if (!notice.ok || !noticeBody.ok) return Response.json({ error: "publish_approval_prompt_failed", detail: noticeBody.description || notice.status }, { status: 502 });
      return Response.json({ ok: true, approval_required: true, project_id: projectId, platforms: ["youtube_shorts", "youtube_long"] });
    }
    if (request.method === "POST" && url.pathname === "/internal/render-event") {
      const expected = await deriveRenderUploadToken(env);
      const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
      if (!expected || !supplied || supplied !== expected) return Response.json({ error: "unauthorized" }, { status: 401 });
      if (!env.DB || !env.TELEGRAM_WORKFLOW) return Response.json({ error: "workflow_unavailable" }, { status: 503 });
      let body; try { body = await request.json(); } catch { return Response.json({ error: "invalid_json" }, { status: 400 }); }
      const projectId = String(body?.project_id || "");
      const userId = String(body?.user_id || "");
      const eventType = String(body?.event || "");
      const eventId = String(body?.event_id || "");
      const stage = String(body?.stage || "");
      const stageStatus = String(body?.stage_status || "");
      const aspect = String(body?.aspect || "all");
      const progress = body?.progress && typeof body.progress === "object" && !Array.isArray(body.progress) ? body.progress : {};
      const validStageEvent = eventType !== "stage" || (
        ["animation_authoring", "animation_render", "compositing", "mastering", "final_qc"].includes(stage) &&
        ["running", "completed", "failed"].includes(stageStatus) &&
        ["all", "9:16", "16:9", "4:5"].includes(aspect)
      );
      const validHeartbeatEvent = eventType !== "heartbeat" || (
        Number.isInteger(Number(progress.scene_index)) && Number(progress.scene_index) >= 1 &&
        Number.isInteger(Number(progress.scene_count)) && Number(progress.scene_count) >= Number(progress.scene_index) &&
        Number.isInteger(Number(progress.scene_frame)) && Number(progress.scene_frame) >= 1 &&
        Number.isInteger(Number(progress.scene_frames)) && Number(progress.scene_frames) >= Number(progress.scene_frame) &&
        Number.isInteger(Number(progress.completed_frames)) && Number(progress.completed_frames) >= 1 &&
        Number.isInteger(Number(progress.total_frames)) && Number(progress.total_frames) >= Number(progress.completed_frames) &&
        Number.isFinite(Number(progress.percent)) && Number(progress.percent) >= 0 && Number(progress.percent) <= 100 &&
        ["9:16", "16:9", "4:5"].includes(aspect)
      );
      if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\d{0,19}$/.test(userId) ||
          !["completed", "failed", "stage", "heartbeat"].includes(eventType) || !validStageEvent || !validHeartbeatEvent ||
          !/^[A-Za-z0-9_.-]{1,100}$/.test(eventId)) {
        return Response.json({ error: "invalid_render_event" }, { status: 400 });
      }
      const row = await env.DB.prepare("SELECT user_id FROM projects WHERE project_id = ?").bind(projectId).first();
      if (!row || String(row.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403 });
      if (eventType === "heartbeat") {
        const now = new Date().toISOString();
        const progressSnapshot = {
          stage: stage || "animation_render", aspect,
          scene_index: Number(progress.scene_index), scene_count: Number(progress.scene_count),
          scene_frame: Number(progress.scene_frame), scene_frames: Number(progress.scene_frames),
          completed_frames: Number(progress.completed_frames), total_frames: Number(progress.total_frames),
          percent: Number(progress.percent), run_id: String(body?.run_id || "").slice(0, 80)
        };
        const saved = await env.DB.prepare(
          "UPDATE projects SET updated_at = ?, project_json = json_set(project_json, '$.render.last_progress_at', ?, '$.render.last_progress_event_id', ?, '$.render.progress', json(?), '$.updated_at', ?) WHERE project_id = ? AND user_id = ? AND status NOT IN ('cancelled', 'cleanup_cancelled') AND COALESCE(json_extract(project_json, '$.render.status'), 'queued') IN ('queued', 'rendering')"
        ).bind(now, now, eventId, JSON.stringify(progressSnapshot), now, projectId, userId).run();
        return Response.json({ ok: true, accepted: true, event: "heartbeat", updated: Number(saved?.meta?.changes || 0) > 0 });
      }
      if (eventType === "stage" && stageStatus === "running") {
        const now = new Date().toISOString();
        await env.DB.prepare(
          "UPDATE projects SET updated_at = ?, project_json = json_set(project_json, '$.render.status', 'rendering', '$.render.last_stage_event_at', ?, '$.updated_at', ?) WHERE project_id = ? AND user_id = ? AND status NOT IN ('cancelled', 'cleanup_cancelled') AND COALESCE(json_extract(project_json, '$.render.status'), 'queued') = 'queued'"
        ).bind(now, now, now, projectId, userId).run();
      }
      if (!env.TELEGRAM_WORKFLOW) return Response.json({ error: "workflow_unavailable" }, { status: 503 });
      const update = { auto_render_event: {
        project_id: projectId, user_id: userId, event: eventType, event_id: eventId,
        error: String(body?.error || "").slice(0, 500), stage, stage_status: stageStatus, aspect,
        run_id: String(body?.run_id || eventId).slice(0, 80)
      } };
      try {
        await env.TELEGRAM_WORKFLOW.create({ id: "render-event-" + projectId + "-" + eventId, params: { update } });
      } catch (error) {
        if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) throw error;
      }
      return Response.json({ ok: true, accepted: true, project_id: projectId, event: eventType });
    }
    if (request.method === "POST" && url.pathname === "/internal/demo-asset") return handleDemoAssetUpload(request, env);
    if (request.method === "GET" && url.pathname === "/internal/demo-queue") {
      const supplied = request.headers.get("Authorization") || "";
      if (!env.TELEGRAM_BOT_TOKEN || supplied !== "Bearer " + env.TELEGRAM_BOT_TOKEN) {
        return Response.json({ error: "unauthorized" }, { status: 401 });
      }
      if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503 });
      const now = new Date().toISOString();
      const job = await env.DB.prepare(
        "UPDATE demo_jobs SET status = 'claimed', claimed_at = ? WHERE id = (SELECT id FROM demo_jobs WHERE status = 'queued' OR (status = 'claimed' AND julianday(claimed_at) < julianday('now', '-20 minutes')) ORDER BY created_at ASC LIMIT 1) AND (status = 'queued' OR (status = 'claimed' AND julianday(claimed_at) < julianday('now', '-20 minutes'))) RETURNING id, chat_id"
      ).bind(now).first();
      return Response.json({ job: job || null });
    }
    if (request.method === "GET" && url.pathname === "/health") {
      return Response.json({ ok: true, service: "UNTRACED Telegram Control", configured: Boolean(env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_ALLOWED_USER_IDS && (env.GOOGLE_API_KEY || env.GROQ_API_KEY)) });
    }
    if (request.method === "POST" && url.pathname === "/render-assets") return handleRenderAssetUpload(request, env);
    if (request.method === "POST" && url.pathname === "/news/asset-upload") return handleNewsAssetUpload(request, env);
    if (request.method === "POST" && url.pathname === "/news/render-status") return handleNewsRenderStatus(request, env);
    if (request.method === "POST" && url.pathname === "/reels/asset-upload") return handleReelAssetUpload(request, env);
    if (request.method === "POST" && url.pathname === "/reels/drive-token") {
      const expected = await deriveRenderUploadToken(env);
      const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
      if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
      const body = await request.json().catch(() => ({}));
      const userId = String(body.user_id || "");
      try {
        const accessToken = await getPrivateDriveAccessToken(env, userId);
        return Response.json({ access_token: accessToken, expires_in: 300 }, {
          headers: { "cache-control": "no-store" }
        });
      } catch (error) {
        return Response.json({ error: String(error?.message || error).slice(0, 300) }, { status: 409 });
      }
    }
    if (request.method === "POST" && url.pathname === "/reels/complete") {
      const expected = await deriveRenderUploadToken(env);
      const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
      if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
      const body = await request.json().catch(() => ({}));
      const projectId = String(body.project_id || "");
      const userId = String(body.user_id || "");
      const fileId = String(body.drive_file_id || "");
      const fileName = String(body.drive_file_name || "UNTRACED_REEL.mp4").slice(0, 180);
      const analysis = body.mode === "analyze";
      if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^\d{1,20}$/.test(userId) || !fileId) {
        return Response.json({ error: "Invalid Reel completion payload." }, { status: 400 });
      }
      const nextStatus = analysis ? "style_analyzed" : "awaiting_video_approval";
      const expectedStatus = analysis ? "analyzing_style" : "rendering";
      const updated = await env.DB.prepare(
        "UPDATE reel_projects SET status = ?, drive_file_id = ?, drive_file_name = ?, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = ?"
      ).bind(nextStatus, fileId, fileName, new Date().toISOString(), projectId, userId, expectedStatus).run();
      if (!Number(updated?.meta?.changes || 0)) return Response.json({ error: "Reel project is no longer at its expected completion stage or does not belong to this user." }, { status: 409 });
      return Response.json({ ok: true, status: nextStatus, project_id: projectId });
    }
    if (request.method === "POST" && url.pathname === "/reels/fail") {
      const expected = await deriveRenderUploadToken(env);
      const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
      if (!expected || !supplied || supplied !== expected) return Response.json({ error: "Unauthorized" }, { status: 401 });
      const body = await request.json().catch(() => ({}));
      const projectId = String(body.project_id || "");
      const userId = String(body.user_id || "");
      const row = await env.DB.prepare("SELECT user_id, status FROM reel_projects WHERE project_id = ?").bind(projectId).first();
      if (!row || String(row.user_id) !== userId) return Response.json({ error: "Reel project not found." }, { status: 404 });
      if (["rendering", "awaiting_video_approval", "cancel_requested", "analyzing_style"].includes(String(row.status))) {
        const terminal = row.status === "cancel_requested" ? "cancelled" : "failed";
        await env.DB.prepare("UPDATE reel_projects SET status = ?, error = ?, updated_at = ? WHERE project_id = ? AND status IN ('rendering','awaiting_video_approval','cancel_requested','analyzing_style')")
          .bind(terminal, String(body.error || "Reel workflow failed").slice(0, 500), new Date().toISOString(), projectId).run();
        await finishCurrentStudioProjectJob(env.DB, projectId, userId,
          terminal === "cancelled" ? "cancelled" : "failed",
          { errorCode: "reel_workflow_failed", error: String(body.error || "Reel workflow failed").slice(0, 500) }
        );
        await releaseStudioProjectLock(env.DB, projectId);
      }
      return Response.json({ ok: true, status: "failed" });
    }
    if (request.method === "POST" && url.pathname === "/render-dialogue-audio") return handleRenderDialogueAudioUpload(request, env);
    if (request.method === "GET" && url.pathname === "/render-dialogue-audio") return handleRenderDialogueAudioDownload(request, env);
    if (request.method === "GET" && url.pathname === "/render-voice-reference") return handleRenderVoiceReferenceDownload(request, env);
    if (request.method === "GET" && url.pathname === "/render-scene-image") {
      const expected = await deriveRenderUploadToken(env);
      const supplied = String(request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
      if (!expected || !supplied || supplied !== expected) return Response.json({ error: "unauthorized" }, { status: 401 });
      if (!env.DB) return Response.json({ error: "database_unavailable" }, { status: 503 });
      const projectId = String(url.searchParams.get("project_id") || "");
      const userId = String(url.searchParams.get("user_id") || "");
      const sceneNumber = Number(url.searchParams.get("scene"));
      const fileId = String(url.searchParams.get("file_id") || "");
      if (!/^[A-Za-z0-9_-]{16,100}$/.test(projectId) || !/^[1-9]\d{0,19}$/.test(userId) || !Number.isInteger(sceneNumber) || sceneNumber < 1 || !fileId) {
        return Response.json({ error: "invalid_scene_asset_request" }, { status: 400 });
      }
      const row = await env.DB.prepare("SELECT user_id, project_json FROM projects WHERE project_id = ?").bind(projectId).first();
      if (!row || String(row.user_id) !== userId) return Response.json({ error: "project_owner_mismatch" }, { status: 403 });
      let project;
      try { project = JSON.parse(row.project_json || "{}"); } catch { return Response.json({ error: "invalid_project_data" }, { status: 409 }); }
      const scene = (project.production?.scenes || []).find((item) => Number(item.scene) === sceneNumber);
      if (!scene || String(scene.drive_file_id || "") !== fileId) return Response.json({ error: "scene_asset_not_owned_by_project" }, { status: 404 });
      try {
        const bytes = await downloadPrivateDriveImage(env, userId, fileId);
        return new Response(bytes, { headers: { "content-type": "image/jpeg", "cache-control": "no-store", "content-length": String(bytes.byteLength) } });
      } catch (error) {
        return Response.json({ error: String(error?.message || error).slice(0, 300) }, { status: 502 });
      }
    }
    if (request.method !== "POST" || url.pathname !== "/webhook") return new Response("Not found", { status: 404 });
    if (!env.TELEGRAM_BOT_TOKEN || !env.TELEGRAM_ALLOWED_USER_IDS) return new Response("Bot configuration incomplete", { status: 503 });
    const suppliedSecret = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
    if (suppliedSecret !== await webhookSecret(env.TELEGRAM_BOT_TOKEN)) return new Response("Unauthorized", { status: 401 });
    let update;
    try { update = await request.json(); } catch { return new Response("Invalid JSON", { status: 400 }); }
    if (!Number.isInteger(update?.update_id)) return new Response("Invalid Telegram update", { status: 400 });
    // One-time Google Flow remote-browser smoke test. The signed Live View URL is
    // sent only to the requesting authorized Telegram account; it is a credential.
    const incomingText = String(update.message?.text || "").trim();
    const incomingCommand = incomingText.split(/\s+/, 1)[0].split("@", 1)[0].toLowerCase();
    if (update.message && incomingCommand === "/connectflow") {
      const senderId = String(update.message.from?.id || "");
      const allowed = String(env.TELEGRAM_ALLOWED_USER_IDS || "").split(",").map((value) => value.trim()).filter(Boolean);
      if (!senderId || !allowed.includes(senderId)) {
        await sendTelegramText(env, update.message.chat.id, "⛔ This command is not available for this account.");
        return new Response("ok", { status: 200 });
      }
      if (update.message.chat?.type !== "private" || String(update.message.chat.id) !== senderId) {
        await sendTelegramText(env, update.message.chat.id, "For security, /connectflow works only in your private chat with this bot.");
        return new Response("ok", { status: 200 });
      }
      if (!env.BROWSER) {
        await sendTelegramText(env, update.message.chat.id, "Browser Run binding is not active on this Worker yet. No login session was created.");
        return new Response("ok", { status: 200 });
      }
      let reusedSession = false;
      try {
        if (!env.DB) throw new Error("D1 session storage is unavailable; no browser was started.");
        const session = await getOrCreateFlowBrowserSession(env, senderId);
        reusedSession = session.reused;
        const target = await env.BROWSER.devtools.newTarget(session.sessionId, "https://labs.google/fx/tools/flow");
        const liveView = await env.BROWSER.getLiveView(session.sessionId, { targetId: target.id, mode: "tab", expiresInMs: 60 * 60 * 1000 });
        const link = liveView?.devtoolsFrontendUrl;
        if (!link || !link.startsWith("https://live.browser.run/")) throw new Error("Cloudflare did not return a valid Live View URL.");
        const response = await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/sendMessage", {
          method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ chat_id: update.message.chat.id,
            text: "🌐 UNTRACED — GOOGLE FLOW REMOTE SESSION\n" +
              (reusedSession ? "Reusing your existing browser session. " : "A new browser session was created. ") +
              "Sign in to Google Flow if needed. The session may close after 20 minutes idle or when the free daily browser-time limit is reached. Do not share this link; it grants access to the browser session. This command opens Flow only; it does not yet generate images.",
            reply_markup: { inline_keyboard: [[{ text: "Open Google Flow", url: link }]] } })
        });
        const sent = await response.json();
        if (!response.ok || !sent.ok) throw new Error(sent.description || "Telegram could not deliver the private session link.");
      } catch (error) {
        const detail = String(error?.message || error).slice(0, 250);
        const rateLimited = /429|rate.?limit|too many requests/i.test(detail);
        const retryAfter = detail.match(/retryAfter[=: ]+(\d+)/i)?.[1];
        console.error("Google Flow Browser Run session could not start", detail);
        if (rateLimited) {
          await sendTelegramText(env, update.message.chat.id,
            "🟠 Google Flow browser limit reached. The saved session was not deliberately closed. Do not repeat /connectflow rapidly. " +
            (retryAfter ? "Browser Run reported retryAfter=" + retryAfter + " (unit not exposed by this error)." : "Check Browser Run limits before trying again.") +
            " Reuse avoids new acquisitions but does not remove the free daily browser-time cap.");
        } else {
          await sendTelegramText(env, update.message.chat.id, "🟠 Google Flow session could not open: " + detail);
        }
      }
      return new Response("ok", { status: 200 });
    }
    // Immediately turn the approved script message into the single live production status message.
    // Do this in the webhook request so the user sees progress without waiting for Workflow startup.
    if (String(update.callback_query?.data || "").startsWith("approve:") && update.callback_query?.message?.message_id) {
      const message = update.callback_query.message;
      try {
        const statusResponse = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/editMessageText`, {
          method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({
            chat_id: message.chat.id,
            message_id: message.message_id,
            text: "UNTRACED PRODUCTION\n✅ Script approved — starting production now…",
            reply_markup: { inline_keyboard: [] }
          })
        });
        const statusBody = await statusResponse.json();
        if (!statusResponse.ok || !statusBody.ok) console.warn("Immediate production status update failed", statusBody.description || statusResponse.status);
      } catch (statusError) {
        console.warn("Immediate production status update failed", statusError);
      }
    }
    // Acknowledge button taps in the webhook request, before the durable workflow is queued.
    // Telegram callback query IDs expire quickly and must never be answered from a delayed workflow.
    if (update.callback_query?.id) {
      const callbackId = update.callback_query.id;
      try {
        const ackResponse = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/answerCallbackQuery`, {
          method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ callback_query_id: callbackId })
        });
        const ackBody = await ackResponse.json();
        if (!ackResponse.ok || !ackBody.ok) console.warn("Immediate Telegram callback acknowledgement failed", ackBody.description || ackResponse.status);
      } catch (ackError) {
        console.warn("Immediate Telegram callback acknowledgement failed", ackError);
      }
      // Downstream handlers must not try to answer an already-acknowledged/expired callback again.
      update.callback_query.id = null;
    }
    // Keep /status independent from Durable Workflow queue health.
    const messageText = String(update.message?.text || "").trim();
    const messageCommand = messageText.split(/\s+/, 1)[0].split("@", 1)[0].toLowerCase();
    if (update.message && messageCommand === "/status") {
      const statusChatId = update.message.chat.id;
      // Send a prompt acknowledgement before any D1 reads so Telegram users
      // never see a silent command while the status lookup is running.
      let acknowledgement = null;
      try {
        const ack = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            chat_id: statusChatId,
            text: "UNTRACED STATUS\nChecking the latest saved project status…"
          })
        });
        const ackBody = await ack.json();
        if (!ack.ok || !ackBody.ok) throw new Error(ackBody.description || "Telegram status acknowledgement failed");
        acknowledgement = ackBody.result;
        // Reuse this exact message as the persistent live status; never delete the only visible reply.
        update.__status_ack_message_id = Number(acknowledgement?.message_id || 0);
      } catch (ackError) {
        console.error("Telegram /status acknowledgement failed", ackError);
      }
      try {
        await processTelegramUpdate(env, update);
      } catch (statusError) {
        console.error("Direct Telegram /status handling failed", statusError);
        const failureText = "UNTRACED STATUS\nStatus check failed: " + String(statusError?.message || statusError).slice(0, 250);
        try {
          if (acknowledgement?.message_id) {
            const failureResponse = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/editMessageText`, {
              method: "POST",
              headers: { "content-type": "application/json" },
              body: JSON.stringify({ chat_id: statusChatId, message_id: acknowledgement.message_id, text: failureText })
            });
            const failureBody = await failureResponse.json();
            if (!failureResponse.ok || !failureBody.ok) throw new Error(failureBody.description || "Could not update status failure message");
          } else {
            await sendTelegramText(env, statusChatId, failureText);
          }
        } catch (replyError) {
          console.error("Telegram /status fallback reply failed", replyError);
          try { await sendTelegramText(env, statusChatId, failureText); } catch {}
        }
      }
      return new Response("ok", { status: 200 });
    }
    // Cancellation is a control-plane action, not a production workflow. Handle it
    // directly like /status so a stuck/failed Durable Workflow cannot leave the
    // user without a reply or keep the project lock held.
    if (update.message && messageCommand === "/cancelproject") {
      const cancelChatId = update.message.chat.id;
      let acknowledgement = null;
      try {
        const ack = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            chat_id: cancelChatId,
            text: "UNTRACED CANCEL\\nProcessing project cancellation…"
          })
        });
        const ackBody = await ack.json();
        if (!ack.ok || !ackBody.ok) throw new Error(ackBody.description || "Telegram cancellation acknowledgement failed");
        acknowledgement = ackBody.result;
      } catch (ackError) {
        console.error("Telegram /cancelproject acknowledgement failed", ackError);
      }
      try {
        await processTelegramUpdate(env, update);
      } catch (cancelError) {
        console.error("Direct Telegram /cancelproject handling failed", cancelError);
        const failureText = "UNTRACED CANCEL\\nCancellation failed: " + String(cancelError?.message || cancelError).slice(0, 250);
        try {
          if (acknowledgement?.message_id) {
            const failureResponse = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/editMessageText`, {
              method: "POST",
              headers: { "content-type": "application/json" },
              body: JSON.stringify({ chat_id: cancelChatId, message_id: acknowledgement.message_id, text: failureText })
            });
            const failureBody = await failureResponse.json();
            if (!failureResponse.ok || !failureBody.ok) throw new Error(failureBody.description || "Could not update cancellation failure message");
          } else {
            await sendTelegramText(env, cancelChatId, failureText);
          }
        } catch (replyError) {
          console.error("Telegram /cancelproject fallback reply failed", replyError);
          try { await sendTelegramText(env, cancelChatId, failureText); } catch {}
        }
      }
      return new Response("ok", { status: 200 });
    }
    try {
      await env.TELEGRAM_WORKFLOW.create({ id: `telegram-${update.update_id}`, params: { update } });
    } catch (error) {
      if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) throw error;
    }
    return new Response("ok", { status: 200 });
  }
};

// Release sync: redeploy the production Worker after the 2D engine merge fd c6a165.
// Deployment trigger: verified PR #132 scene-engine release 0e233fd2.
