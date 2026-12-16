import { WorkflowEntrypoint } from "cloudflare:workers";
import { isCurrentProjectForOwner } from "./project_activity.js";
import { classifyProductionError, canAutoRepairStage, classifyImageStageResult } from "./production_supervisor.js";
import { buildProductionAgentPlan, runProductionAgentPlan } from "./agent_orchestrator.js";
import { acquireProductionWorkflowLockWithRetry, heartbeatProductionWorkflowLock, releaseProductionWorkflowLock } from "./production_lock.js";
import { processTelegramUpdate, advanceApprovedSeriesPart, sendTelegramText, updateTelegramProductionProgress, markProductionFailure, clearProductionFailure, generateApprovedProductionStage, generateApprovedCharacterStage, generateApprovedCharacterReferencesStage, generateApprovedSceneStage, generateApprovedVoiceStage, prepareApprovedDialogueStage, deliverApprovedFlowManifest, generateApprovedImagesStage, validateApprovedImagesQualityStage, dispatchApprovedRender, handleRenderEvent } from "./telegram.js";

export class TelegramUpdateWorkflow extends WorkflowEntrypoint {
  async run(event, step) {
    const update = event.payload?.update;
    if (!update) return { skipped: true };
    if (update.auto_render_event) return handleRenderEvent(this.env, update);
    const chatId = Number(update.message?.chat?.id || update.callback_query?.message?.chat?.id || update.callback_query?.from?.id || 0);
    let currentStage = "Telegram update";
    let productionLock = null;
    const approvalAction = String(update.callback_query?.data || "").startsWith("approve:");
    const callbackAction = String(update.callback_query?.data || "").split(":")[0];
    const requiresProductionLock = approvalAction || ["video_approve", "variant_approve"].includes(callbackAction) || update.auto_pack_resume || update.auto_image_resume ||
      update.auto_scene_resume || update.auto_supervisor_resume || update.auto_dialogue_resume || update.auto_narration_resume || update.auto_video_revision;
    try {
      if (requiresProductionLock && this.env.DB) {
        const ref = String(update.callback_query?.data || "").split(":")[1] || "";
        const row = ref
          ? await this.env.DB.prepare("SELECT project_id FROM callback_refs WHERE ref = ?").bind(ref).first()
          : null;
        if (row?.project_id) {
          const ownerId = String(event.instanceId || event.id || update.update_id || update.callback_query?.id || "");
          if (!ownerId) throw new Error("Production workflow cannot start without a stable workflow instance ID.");
          const acquired = await acquireProductionWorkflowLockWithRetry(
            this.env.DB, row.project_id, ownerId, "queued",
            {
              attempts: 15,
              wait: (attempt) => step.sleep("wait-for-project-lock-" + attempt, "2 seconds")
            }
          );
          if (!acquired) {
            console.log("Skipped duplicate production workflow after bounded lock wait; another workflow still owns project " + row.project_id);
            return { processed: true, skipped: true, reason: "project_workflow_already_active" };
          }
          productionLock = { projectId: row.project_id, ownerId };
          update.production_lock_owner = ownerId;
        }
      }
      await step.do("process-telegram-update", {
        retries: { limit: 2, delay: "5 seconds", backoff: "exponential" },
        timeout: "15 minutes"
      }, async () => {
        if (!update.auto_approved_project) await processTelegramUpdate(this.env, update);
        return { processed: true, update_id: update.update_id };
      });
      if (["video_approve", "variant_approve"].includes(callbackAction)) {
        currentStage = "Series sequencing after approved part video";
        await step.do("advance-approved-series-part", {
          retries: { limit: 2, delay: "10 seconds", backoff: "exponential" },
          timeout: "15 minutes"
        }, async () => advanceApprovedSeriesPart(this.env, update));
      }
      if (update.auto_approved_project || update.auto_pack_resume || update.auto_image_resume || update.auto_scene_resume || update.auto_supervisor_resume || update.auto_dialogue_resume || update.auto_narration_resume || String(update.callback_query?.data || "").startsWith("approve:")) {
        await clearProductionFailure(this.env, update);
      }
      if (update.auto_video_revision) {
        currentStage = "Re-rendering both revised video deliverables";
        await step.do("render-both-video-revision-outputs", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "90 minutes"
        }, async () => dispatchApprovedRender(this.env, update));
        return { processed: true, video_revision: true };
      }
      const planMode = update.auto_render_recovery ? "render_recovery" : update.auto_narration_resume ? "narration_resume" : update.auto_dialogue_resume ? "dialogue_resume" : update.auto_pack_resume ? "pack" : update.auto_image_resume ? "images" : update.auto_scene_resume ? "scene_resume" : "full";
      if (update.auto_pack_resume || update.auto_image_resume || update.auto_scene_resume || update.auto_dialogue_resume || update.auto_narration_resume || approvalAction) {
        // Default to preview-first: skip visual QC while retaining the
        // images -> render dependency. Set PREVIEW_FIRST_QC_DEFERRED="false"
        // only after the first complete episode has been reviewed.
        const plan = buildProductionAgentPlan(planMode, {
          deferVisualQc: String(this.env.PREVIEW_FIRST_QC_DEFERRED || "true").toLowerCase() !== "false"
        });
        const handlers = {
          voice: async () => {
            currentStage = "Narration audio generation (Narration Agent)";
            return generateApprovedVoiceStage(this.env, update, { narrationOnly: true });
          },
          dialogue: async () => {
            currentStage = "Scene-specific character dialogue (Dialogue Audio Agent)";
            return prepareApprovedDialogueStage(this.env, update);
          },
          character: async () => {
            currentStage = "Character Bible generation (Character Agent)";
            return generateApprovedCharacterStage(this.env, update);
          },
          character_references: async ({ step: referenceStep }) => {
            currentStage = "Canonical 2D anime character references (Character Reference Agent)";
            return generateApprovedCharacterReferencesStage(this.env, update, referenceStep);
          },
          scene: async ({ step: sceneStep }) => {
            currentStage = "Scene prompt generation (Scene Agent)";
            return generateApprovedSceneStage(this.env, update, sceneStep);
          },
          flow: async () => {
            currentStage = "Scene timing and Flow manifest (Flow Agent)";
            return deliverApprovedFlowManifest(this.env, update);
          },
          images: async ({ step: imageStep }) => {
            currentStage = "AI scene image generation (Image Agent)";
            const parentWorkflowId = event.instanceId || event.id || update.production_lock_owner || update.update_id;
            // One scene batch per durable Workflow instance. Keeping dozens of
            // step.do() calls in a single WorkflowEntrypoint invocation exhausts
            // Cloudflare's per-invocation subrequest budget before long episodes
            // finish. generateApprovedImagesStage checkpoints one scene and queues
            // the next Workflow instance; the project lock is released when this
            // parent returns, and the child acquires it before continuing.
            if (productionLock) {
              const alive = await heartbeatProductionWorkflowLock(
                this.env.DB, productionLock.projectId, productionLock.ownerId, "image_batch_0"
              );
              if (!alive) throw new Error("Production workflow lock was lost before image batch 0.");
            }
            return await imageStep.do(
              "image-generation-batch-0",
              { retries: { limit: 1, delay: "30 seconds", backoff: "exponential" }, timeout: "15 minutes" },
              async () => generateApprovedImagesStage(this.env, update, parentWorkflowId)
            );
          },
          image_qc: async () => {
            currentStage = "Scene image inspection and correction (Image Quality Supervisor)";
            return validateApprovedImagesQualityStage(this.env, update);
          },
          render: async () => {
            currentStage = "Video assembly and rendering (Editor Agent)";
            return dispatchApprovedRender(this.env, update);
          }
        };
        await runProductionAgentPlan({
          plan,
          step,
          handlers,
          maxConcurrency: 2,
          onAgentStatus: async ({ status, agent, result }) => {
            if (status === "waiting") {
              const reason = result?.blocked ? "blocked" : result?.paused ? "paused" : "waiting for the next durable checkpoint";
              await updateTelegramProductionProgress(this.env, update,
                "🟡 " + agent.name + " saved its current checkpoint and is " + reason + ". Downstream agents, including Editor/Render, are held until this stage is ready.");
            }
            if (status === "running") {
              currentStage = agent.name;
              if (productionLock) {
                const alive = await heartbeatProductionWorkflowLock(
                  this.env.DB, productionLock.projectId, productionLock.ownerId, agent.id
                );
                if (!alive) throw new Error("Production workflow lock was lost before " + agent.name + "; downstream requests are stopped.");
              }
              await updateTelegramProductionProgress(this.env, update,
                "🤖 Master Agent delegated work to " + agent.name + ": " + agent.responsibility + ".");
            }
          }
        });
      }
      return { processed: true };
    } catch (error) {
      let finalError = error;
      const diagnosis = classifyProductionError(error);
      if (canAutoRepairStage(currentStage, diagnosis) && !update.auto_supervisor_repair_attempted) {
        try {
          await updateTelegramProductionProgress(this.env, update,
            "🛠️ Supervisor detected " + diagnosis.category + ". Reusing saved checkpoints and repairing the scene-production stage (one safe retry)…");
          if (/^Narration audio generation/i.test(currentStage)) {
            const narrationResult = await step.do("supervisor-safe-repair-narration-stage", {
              retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
              timeout: "15 minutes"
            }, async () => generateApprovedVoiceStage(this.env, update, { narrationOnly: true }));
            await updateTelegramProductionProgress(this.env, update,
              "✅ Narration Agent recovered from the provider cooldown. Approved script and saved assets were reused; scene production will resume from its saved checkpoint.");
            return { processed: true, recovered: true, narration_only: true, narration: narrationResult, diagnosis };
          }
          await step.do("supervisor-safe-repair-character-stage", {
            retries: { limit: 1, delay: "20 seconds", backoff: "exponential" },
            timeout: "1 hour"
          }, async () => {
            update.auto_supervisor_repair_attempted = true;
            return generateApprovedCharacterStage(this.env, update);
          });
          // A failed Durable step name is immutable. Give the supervisor's
          // checkpoint-preserving retry a fresh namespace so it can execute
          // the same missing scene instead of replaying the exhausted step.
          update.scene_recovery_nonce = String(event.instanceId || event.id || Date.now())
            .replace(/[^A-Za-z0-9_-]/g, "").slice(-24) || "supervisor";
          await generateApprovedSceneStage(this.env, update, step);
          currentStage = "Scene timing and Flow manifest (after repair)";
          await step.do("supervisor-after-repair-flow-manifest", {
            retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
            timeout: "10 minutes"
          }, async () => deliverApprovedFlowManifest(this.env, update));
          currentStage = "AI scene image generation (after repair)";
          const imageResult = await step.do("supervisor-after-repair-scene-images", {
            retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
            timeout: "1 hour"
          }, async () => generateApprovedImagesStage(this.env, update));
          const imageState = classifyImageStageResult(imageResult);
          if (imageState.state === "queued") {
            await updateTelegramProductionProgress(this.env, update,
              "🟡 AI Supervisor repaired the preparation error. Scene-image continuation is queued ("
              + Number(imageResult.generated || 0) + "/" + Number(imageResult.total || 0)
              + "). Rendering is correctly held until all scene images are saved.");
            return { processed: true, recovered: true, waiting_for_images: true, diagnosis };
          }
          if (imageState.state !== "ready") {
            throw new Error("AI Supervisor image stage incomplete: " + imageState.reason
              + " Generated " + imageState.generated + "/" + imageState.total
              + "; status=" + imageState.status + ". Render was not started.");
          }
          currentStage = "Cloud video rendering (after repair)";
          await step.do("supervisor-after-repair-cloud-render", {
            retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
            timeout: "1 hour"
          }, async () => dispatchApprovedRender(this.env, update));
          await updateTelegramProductionProgress(this.env, update,
            "✅ AI Supervisor repaired the preparation error. All scene images are checkpointed and cloud rendering has been dispatched.");
          return { processed: true, recovered: true, diagnosis };
        } catch (repairError) {
          finalError = repairError;
          console.error("AI Supervisor safe repair failed", currentStage, repairError);
        }
      }
      console.error("Telegram workflow failed at " + currentStage, finalError);
      let failureSaved = false;
      let failureProjectId = null;
      try {
        const saved = await markProductionFailure(this.env, update, currentStage, finalError);
        failureSaved = Boolean(saved.saved);
        failureProjectId = saved.projectId || null;
      } catch (saveError) {
        console.error("Could not persist production failure", saveError);
      }
      let shouldNotify = Boolean(chatId && failureProjectId);
      if (shouldNotify && this.env.DB) {
        try {
          shouldNotify = await isCurrentProjectForOwner(this.env.DB, failureProjectId);
        } catch (activityError) {
          // Fail closed: an old workflow must never overwrite the active project's Telegram status.
          shouldNotify = false;
          console.error("Could not verify active project before sending failure alert", activityError);
        }
      }
      if (shouldNotify) {
        try {
          await step.do("notify-telegram-error", async () => {
            const reason = String(finalError?.message || finalError).slice(0, 350);
            const savedNote = failureSaved
              ? "Project error saved. Your approved script and generated assets are preserved."
              : "Project error could not be saved; please send /status.";
            const autoRetryPending = /scene prompt generation/i.test(currentStage) &&
              /ai providers unavailable|cooling until|rate.?limit|quota exceeded|resource exhausted|temporar(?:y|ily)|network|fetch failed|socket|timeout|timed out|connection reset|service unavailable|overloaded|http 429/.test(reason.toLowerCase());
            const alert = [
              "🚨 UNTRACED AI STUDIO — " + (autoRetryPending ? "AUTO-RETRY ALERT" : "ERROR ALERT"),
              autoRetryPending ? "🟡 Waiting for free AI provider — automatic retry scheduled" : "🔴 Production stopped",
              "Project: " + String(failureProjectId || "Current project"),
              "Stage: " + currentStage,
              "Reason: " + reason,
              savedNote,
              autoRetryPending
                ? "Saved scenes and approved assets are preserved. Supervisor checks every 2 minutes and resumes from the next missing scene when a free provider is available. No need to press /produce."
                : "Use /status for the latest saved checkpoint. Manual review may be required."
            ].join("\n");
            // Always send a NEW Telegram message for failures, even when the live
            // status card is editable. Retryable provider outages are not terminal.
            await sendTelegramText(this.env, chatId, alert);
            await updateTelegramProductionProgress(this.env, update,
              autoRetryPending
                ? "🟡 WAITING FOR FREE AI PROVIDER — automatic retry is scheduled. Saved checkpoints will be reused.\nStage: " + currentStage + "\nReason: " + reason
                : "❌ Production stopped\nStage: " + currentStage + "\nReason: " + reason + "\n" + savedNote);
            return { notified: true, separate_error_alert: true };
          });
        } catch (notifyError) {
          console.error("Could not notify Telegram user", notifyError);
        }
      } else if (chatId) {
        console.log("Suppressed stale-project Telegram failure alert", failureProjectId || "unknown");
      }
      throw finalError;
    } finally {
      if (productionLock) {
        try {
          await releaseProductionWorkflowLock(this.env.DB, productionLock.projectId, productionLock.ownerId);
        } catch (releaseError) {
          console.error("Could not release production workflow lock", productionLock.projectId, releaseError);
        }
      }
    }
  }
}
