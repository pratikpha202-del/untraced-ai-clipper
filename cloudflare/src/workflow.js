import { WorkflowEntrypoint } from "cloudflare:workers";
import { classifyProductionError, canAutoRepairStage } from "./production_supervisor.js";
import { processTelegramUpdate, sendTelegramText, updateTelegramProductionProgress, markProductionFailure, clearProductionFailure, generateApprovedProductionStage, generateApprovedVoiceStage, deliverApprovedFlowManifest, generateApprovedImagesStage, dispatchApprovedRender } from "./telegram.js";

export class TelegramUpdateWorkflow extends WorkflowEntrypoint {
  async run(event, step) {
    const update = event.payload?.update;
    if (!update) return { skipped: true };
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
      if (update.auto_approved_project || update.auto_pack_resume || update.auto_image_resume || update.auto_supervisor_resume || String(update.callback_query?.data || "").startsWith("approve:")) {
        await clearProductionFailure(this.env, update);
      }
      if (update.auto_pack_resume) {
        currentStage = "Resume: Flow manifest";
        await step.do("resume-ready-pack-flow-manifest", {
          retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
          timeout: "10 minutes"
        }, async () => deliverApprovedFlowManifest(this.env, update));
        currentStage = "Resume: scene image generation";
        await step.do("resume-ready-pack-free-images", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedImagesStage(this.env, update));
        currentStage = "Resume: video rendering";
        await step.do("resume-ready-pack-cloud-render", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => dispatchApprovedRender(this.env, update));
      } else if (update.auto_image_resume) {
        currentStage = "Resume: scene image generation";
        await step.do("resume-free-scene-images", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedImagesStage(this.env, update));
        currentStage = "Resume: video rendering";
        await step.do("resume-self-hosted-render", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => dispatchApprovedRender(this.env, update));
      } else if (String(update.callback_query?.data || "").startsWith("approve:")) {
        currentStage = "Narration audio generation";
        await step.do("approved-production-voice", {
          retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedVoiceStage(this.env, update));
        currentStage = "Character and scene preparation";
        await step.do("approved-production-scenes", {
          retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedProductionStage(this.env, update));
        currentStage = "Scene timing and Flow manifest";
        await step.do("approved-production-flow-manifest", {
          retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
          timeout: "10 minutes"
        }, async () => deliverApprovedFlowManifest(this.env, update));
        currentStage = "AI scene image generation";
        await step.do("approved-production-free-images", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedImagesStage(this.env, update));
        currentStage = "Cloud video rendering";
        await step.do("approved-production-self-hosted-render", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => dispatchApprovedRender(this.env, update));
      }
      return { processed: true };
    } catch (error) {
      let finalError = error;
      const diagnosis = classifyProductionError(error);
      if (canAutoRepairStage(currentStage, diagnosis) && !update.auto_supervisor_repair_attempted) {
        try {
          await updateTelegramProductionProgress(this.env, update,
            "🛠️ Supervisor detected " + diagnosis.category + ". Reusing saved checkpoints and repairing the scene-production stage (one safe retry)…");
          await step.do("supervisor-safe-repair-scene-production", async () => {
            update.auto_supervisor_repair_attempted = true;
            return generateApprovedProductionStage(this.env, update);
          });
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
