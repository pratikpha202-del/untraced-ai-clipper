import { WorkflowEntrypoint } from "cloudflare:workers";
import { processTelegramUpdate, sendTelegramText } from "./telegram.js";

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
        await processTelegramUpdate(this.env, update);
        return { processed: true, update_id: update.update_id };
      });
      return { processed: true };
    } catch (error) {
      console.error("Telegram workflow failed", error);
      if (chatId) {
        try {
          await step.do("notify-telegram-error", async () => {
            await sendTelegramText(this.env, chatId, `UNTRACED could not complete the request: ${String(error?.message || error).slice(0, 500)}`);
            return { notified: true };
          });
        } catch (notifyError) { console.error("Could not notify Telegram user", notifyError); }
      }
      throw error;
    }
  }
}
