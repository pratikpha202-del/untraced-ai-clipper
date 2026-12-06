import { WorkflowEntrypoint } from "cloudflare:workers";
import { classifyProductionError, canAutoRepairStage } from "./production_supervisor.js";
import { buildProductionAgentPlan, runProductionAgentPlan } from "./agent_orchestrator.js";
import { processTelegramUpdate, sendTelegramText, updateTelegramProductionProgress, markProductionFailure, clearProductionFailure, generateApprovedProductionStage, generateApprovedCharacterStage, generateApprovedSceneStage, generateApprovedVoiceStage, deliverApprovedFlowManifest, generateApprovedImagesStage, validateApprovedImagesQualityStage, dispatchApprovedRender, handleRenderEvent } from "./telegram.js";

export class TelegramUpdateWorkflow extends WorkflowEntrypoint {
  async run(event, step) {
    const update = event.payload?.update;
    if (!update) return { skipped: true };
    if (update.auto_render_event) return handleRenderEvent(this.env, update);
    const chatId = Number(update.message?.chat?.id || update.callback_query?.message?.chat?.id || update.callback_query?.from?.id || 0);
    let currentStage = "Telegram update";
    try {
      await step.do("process-telegram-update", {
        retries: { limit: 2, delay: "5 seconds", backoff: "exponential" },
        timeout: "15 minutes"
      }, async () => {
        if (!update.auto_approved_project) await processTelegramUpdate(this.env, update);
        return { processed: true, update_id: update.update_id };
      });
      if (update.auto_approved_project || update.auto_pack_resume || update.auto_image_resume || update.auto_scene_resume || update.auto_supervisor_resume || String(update.callback_query?.data || "").startsWith("approve:")) {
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
      const approvalAction = String(update.callback_query?.data || "").startsWith("approve:");
      const planMode = update.auto_pack_resume ? "pack" : update.auto_image_resume ? "images" : update.auto_scene_resume ? "scene_resume" : "full";
      if (update.auto_pack_resume || update.auto_image_resume || update.auto_scene_resume || approvalAction) {
        const plan = buildProductionAgentPlan(planMode);
        const handlers = {
          voice: async () => {
            currentStage = "Narration audio generation (Voice Agent)";
            return generateApprovedVoiceStage(this.env, update);
          },
          character: async () => {
            currentStage = "Character Bible generation (Character Agent)";
            return generateApprovedCharacterStage(this.env, update);
          },
          scene: async ({ step: sceneStep }) => {
            currentStage = "Scene prompt generation (Scene Agent)";
            return generateApprovedSceneStage(this.env, update, sceneStep);
          },
          flow: async () => {
            currentStage = "Scene timing and Flow manifest (Flow Agent)";
            return deliverApprovedFlowManifest(this.env, update);
          },
          images: async () => {
            currentStage = "AI scene image generation (Image Agent)";
            return generateApprovedImagesStage(this.env, update);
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
          onAgentStatus: async ({ status, agent }) => {
            if (status === "running") {
              currentStage = agent.name;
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
          await step.do("supervisor-safe-repair-character-stage", {
            retries: { limit: 1, delay: "20 seconds", backoff: "exponential" },
            timeout: "1 hour"
          }, async () => {
            update.auto_supervisor_repair_attempted = true;
            return generateApprovedCharacterStage(this.env, update);
          });
          await generateApprovedSceneStage(this.env, update, step);
          currentStage = "Scene timing and Flow manifest (after repair)";
          await step.do("supervisor-after-repair-flow-manifest", {
            retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
            timeout: "10 minutes"
          }, async () => deliverApprovedFlowManifest(this.env, update));
          currentStage = "AI scene image generation (after repair)";
          await step.do("supervisor-after-repair-scene-images", {
            retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
            timeout: "1 hour"
          }, async () => generateApprovedImagesStage(this.env, update));
          currentStage = "Cloud video rendering (after repair)";
          await step.do("supervisor-after-repair-cloud-render", {
            retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
            timeout: "1 hour"
          }, async () => dispatchApprovedRender(this.env, update));
          await updateTelegramProductionProgress(this.env, update,
            "✅ AI Supervisor repaired the scene-production error, verified the saved production pack, and resumed the next stages.");
          return { processed: true, recovered: true, diagnosis };
        } catch (repairError) {
          finalError = repairError;
          console.error("AI Supervisor safe repair failed", currentStage, repairError);
        }
      }
      console.error("Telegram workflow failed at " + currentStage, finalError);
      let failureSaved = false;
      try {
        const saved = await markProductionFailure(this.env, update, currentStage, finalError);
        failureSaved = Boolean(saved.saved);
      } catch (saveError) {
        console.error("Could not persist production failure", saveError);
      }
      if (chatId) {
        try {
          await step.do("notify-telegram-error", async () => {
            const reason = String(finalError?.message || finalError).slice(0, 350);
            const savedNote = failureSaved
              ? "Project error saved. Your approved script and generated assets are preserved."
              : "Project error could not be saved; please send /status.";
            if (update.callback_query) {
              await updateTelegramProductionProgress(this.env, update,
                "❌ Production stopped\nStage: " + currentStage + "\nReason: " + reason + "\n" + savedNote);
            } else {
              await sendTelegramText(this.env, chatId,
                "UNTRACED could not complete the request.\nStage: " + currentStage + "\nReason: " + reason);
            }
            return { notified: true };
          });
        } catch (notifyError) {
          console.error("Could not notify Telegram user", notifyError);
        }
      }
      throw finalError;
    }
  }
}
