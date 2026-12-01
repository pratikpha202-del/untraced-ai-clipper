import { createHash } from "node:crypto";
const token = process.env.TELEGRAM_BOT_TOKEN;
const accountId = process.env.CLOUDFLARE_ACCOUNT_ID;
const apiToken = process.env.CLOUDFLARE_API_TOKEN;
if (!token || !accountId || !apiToken) throw new Error("Telegram token and Cloudflare account credentials are required.");
const response = await fetch(`https://api.cloudflare.com/client/v4/accounts/${accountId}/workers/subdomain`, { headers: { authorization: `Bearer ${apiToken}` } });
const body = await response.json();
if (!response.ok || !body.success || !body.result?.subdomain) throw new Error("Could not read the Cloudflare workers.dev subdomain. Enable workers.dev for this account first.");
const workerUrl = `https://untraced-telegram-control.${body.result.subdomain}.workers.dev/webhook`;
const secret = createHash("sha256").update(token).digest("hex");
const result = await fetch(`https://api.telegram.org/bot${token}/setWebhook`, {
  method: "POST", headers: { "content-type": "application/json" },
  body: JSON.stringify({ url: workerUrl, secret_token: secret, allowed_updates: ["message", "callback_query"], drop_pending_updates: false })
});
const resultBody = await result.json();
if (!result.ok || !resultBody.ok) throw new Error(resultBody.description || "Telegram webhook registration failed.");
console.log("Telegram webhook registered:", workerUrl);
