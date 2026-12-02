import { TelegramUpdateWorkflow } from "./workflow.js";
import { handleYoutubeOAuthCallback } from "./youtube_oauth.js";
export { TelegramUpdateWorkflow };

async function webhookSecret(token) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/oauth/youtube/callback") {
      return handleYoutubeOAuthCallback(request, env);
    }
    if (request.method === "GET" && url.pathname === "/health") {
      return Response.json({ ok: true, service: "UNTRACED Telegram Control", configured: Boolean(env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_ALLOWED_USER_IDS && (env.GOOGLE_API_KEY || env.GROQ_API_KEY)) });
    }
    if (request.method !== "POST" || url.pathname !== "/webhook") return new Response("Not found", { status: 404 });
    if (!env.TELEGRAM_BOT_TOKEN || !env.TELEGRAM_ALLOWED_USER_IDS || (!env.GOOGLE_API_KEY && !env.GROQ_API_KEY)) return new Response("Bot configuration incomplete", { status: 503 });
    const suppliedSecret = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
    if (suppliedSecret !== await webhookSecret(env.TELEGRAM_BOT_TOKEN)) return new Response("Unauthorized", { status: 401 });
    let update;
    try { update = await request.json(); } catch { return new Response("Invalid JSON", { status: 400 }); }
    if (!Number.isInteger(update?.update_id)) return new Response("Invalid Telegram update", { status: 400 });
    try {
      await env.TELEGRAM_WORKFLOW.create({ id: `telegram-${update.update_id}`, params: { update } });
    } catch (error) {
      if (!/already exists|duplicate|conflict/i.test(String(error?.message || error))) throw error;
    }
    return new Response("ok", { status: 200 });
  }
};
