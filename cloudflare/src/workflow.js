import { WorkflowEntrypoint } from "cloudflare:workers";
import { processTelegramUpdate, sendTelegramText, updateTelegramProductionProgress, markProductionFailure, clearProductionFailure, generateApprovedProductionStage, generateApprovedVoiceStage, deliverApprovedFlowManifest, generateApprovedImagesStage, dispatchApprovedRender } from "./telegram.js";

export class TelegramUpdateWorkflow extends WorkflowEntrypoint {
  async run(event, step) {
    const update = event.payload?.update;
    if (!update) return { skipped: true };
    const chatId = Number(update.message?.chat?.id || update.callback_query?.message?.chat?.id || update.callback_query?.from?.id || 0);
    try {
      await step.do("process-telegram-update", {
        retries: { limit: 2, delay: "5 seconds", backoff: "exponential" },
        timeout: "15 minutes"
      }, async () => {
        if (!update.auto_approved_project) await processTelegramUpdate(this.env, update);
        return { processed: true, update_id: update.update_id };
      });
      if (update.auto_approved_project || update.auto_pack_resume || update.auto_image_resume || String(update.callback_query?.data || "").startsWith("approve:")) {\n        await clearProductionFailure(this.env, update);\n      }\n      if (update.auto_pack_resume) {
        currentStage = "Resume: Flow manifest";\n        await step.do("resume-ready-pack-flow-manifest", {
          retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
          timeout: "10 minutes"
        }, async () => deliverApprovedFlowManifest(this.env, update));
        currentStage = "Resume: scene image generation";\n        await step.do("resume-ready-pack-free-images", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedImagesStage(this.env, update));
        currentStage = "Resume: video rendering";\n        await step.do("resume-ready-pack-cloud-render", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => dispatchApprovedRender(this.env, update));
      } else if (update.auto_image_resume) {
        currentStage = "Resume: scene image generation";\n        await step.do("resume-free-scene-images", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedImagesStage(this.env, update));
        currentStage = "Resume: video rendering";\n        await step.do("resume-self-hosted-render", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => dispatchApprovedRender(this.env, update));
      } else if (String(update.callback_query?.data || "").startsWith("approve:")) {
        currentStage = "Narration audio generation";\n        await step.do("approved-production-voice", {
          retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedVoiceStage(this.env, update));
        currentStage = "Character and scene preparation";\n        await step.do("approved-production-scenes", {
          retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedProductionStage(this.env, update));
        currentStage = "Scene timing and Flow manifest";\n        await step.do("approved-production-flow-manifest", {
          retries: { limit: 2, delay: "20 seconds", backoff: "exponential" },
          timeout: "10 minutes"
        }, async () => deliverApprovedFlowManifest(this.env, update));
        currentStage = "AI scene image generation";\n        await step.do("approved-production-free-images", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => generateApprovedImagesStage(this.env, update));
        currentStage = "Cloud video rendering";\n        await step.do("approved-production-self-hosted-render", {
          retries: { limit: 1, delay: "30 seconds", backoff: "exponential" },
          timeout: "1 hour"
        }, async () => dispatchApprovedRender(this.env, update));
      }
      return { processed: true };
    } catch (error) {
      console.error("Telegram workflow failed", error);
      if (chatId) {
        try {
          await step.do("notify-telegram-error", async () => {
            if (update.callback_query) {
              await updateTelegramProductionProgress(this.env, update, "❌ Production stopped\nStage: " + currentStage + "\\nReason: " + String(error?.message || error).slice(0, 350) + (failureSaved ? "\\nProject error saved. Your approved script and generated assets are preserved." : "\\nProject error could not be saved; please send /status."));
            } else {
              await sendTelegramText(this.env, chatId, "UNTRACED could not complete the request.\\nStage: " + currentStage + "\\nReason: " + String(error?.message || error).slice(0, 400));
            }
            return { notified: true };
          });
        } catch (notifyError) { console.error("Could not notify Telegram user", notifyError); }
      }
      throw error;
    }
  }
}
