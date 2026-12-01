import { createHash } from "node:crypto";
const token = process.env.TELEGRAM_BOT_TOKEN;
const accountId = process.env.CLOUDFLARE_ACCOUNT_ID;
const apiToken = process.env.CLOUDFLARE_API_TOKEN;
if (!token || !accountId || !apiToken) throw new Error("Telegram token and Cloudflare account credentials are required.");
const apiBase = `https://api.cloudflare.com/client/v4/accounts/${accountId}/workers/subdomain`;
const headers = { authorization: `Bearer ${apiToken}`, "content-type": "application/json" };
async function readSubdomain() {
  const response = await fetch(apiBase, { headers });
  const body = await response.json();
  if (!response.ok || !body.success) throw new Error(body.errors?.map((item) => item.message).join("; ") || "Could not read workers.dev subdomain.");
  return body.result?.subdomain || "";
}
let subdomain = await readSubdomain();
if (!subdomain) {
  // Stable account-derived name avoids asking the user to choose a public hostname.
  const candidate = `untraced-${accountId.slice(0, 8).toLowerCase()}`;
  const response = await fetch(apiBase, {
    method: "PUT", headers,
    body: JSON.stringify({ subdomain: candidate })
  });
  const body = await response.json();
  if (!response.ok || !body.success || !body.result?.subdomain) {
    throw new Error(body.errors?.map((item) => item.message).join("; ") || "Could not provision the free workers.dev subdomain.");
  }
  subdomain = body.result.subdomain;
}
const workerUrl = `https://untraced-telegram-control.${subdomain}.workers.dev/webhook`;
const secret = createHash("sha256").update(token).digest("hex");
const result = await fetch(`https://api.telegram.org/bot${token}/setWebhook`, {
  method: "POST", headers: { "content-type": "application/json" },
  body: JSON.stringify({ url: workerUrl, secret_token: secret, allowed_updates: ["message", "callback_query"], drop_pending_updates: false })
});
const resultBody = await result.json();
if (!result.ok || !resultBody.ok) throw new Error(resultBody.description || "Telegram webhook registration failed.");
console.log("Telegram webhook registered:", workerUrl);
