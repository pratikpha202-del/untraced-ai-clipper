import { createHash } from "node:crypto";

const token = process.env.TELEGRAM_BOT_TOKEN;
const accountId = process.env.CLOUDFLARE_ACCOUNT_ID;
const apiToken = process.env.CLOUDFLARE_API_TOKEN;
if (!token || !accountId || !apiToken) {
  throw new Error("Telegram token and Cloudflare account credentials are required.");
}

const apiBase = `https://api.cloudflare.com/client/v4/accounts/${accountId}/workers/subdomain`;
const headers = {
  authorization: `Bearer ${apiToken}`,
  "content-type": "application/json"
};

async function readSubdomain() {
  const response = await fetch(apiBase, { headers });
  const body = await response.json();
  if (!response.ok || !body.success) {
    throw new Error(body.errors?.map((item) => item.message).join("; ") || "Could not read workers.dev subdomain.");
  }
  return body.result?.subdomain || "";
}

async function fetchTelegramWithRetry(url, options, maxAttempts = 5) {
  let lastError;
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      const response = await fetch(url, {
        ...options,
        signal: AbortSignal.timeout(20_000)
      });
      const body = await response.json().catch(() => ({}));
      const retryable = response.status === 429 || response.status >= 500 ||
        (response.ok && body.ok === false && Number(body.error_code) >= 500);
      if (!response.ok || body.ok !== true) {
        const error = new Error(body.description || `Telegram webhook request failed (HTTP ${response.status}).`);
        if (!retryable) throw error;
        lastError = error;
        if (attempt === maxAttempts) break;
        const retryAfter = Number(response.headers.get("retry-after"));
        const delayMs = Number.isFinite(retryAfter) && retryAfter > 0
          ? Math.min(retryAfter * 1000, 30_000)
          : Math.min(2 ** attempt * 1000, 30_000);
        console.warn(`Telegram webhook registration temporarily unavailable (attempt ${attempt}/${maxAttempts}); retrying in ${delayMs / 1000}s.`);
        await new Promise((resolve) => setTimeout(resolve, delayMs));
        continue;
      }
      return body;
    } catch (error) {
      lastError = error;
      if (attempt === maxAttempts) break;
      // Retry transport failures and timeouts; fail immediately for explicit Telegram 4xx responses.
      if (error?.message?.startsWith("Telegram webhook request failed") &&
          !/HTTP (429|5\d\d)/.test(error.message)) {
        throw error;
      }
      const delayMs = Math.min(2 ** attempt * 1000, 30_000);
      console.warn(`Telegram webhook network error (attempt ${attempt}/${maxAttempts}); retrying in ${delayMs / 1000}s.`);
      await new Promise((resolve) => setTimeout(resolve, delayMs));
    }
  }
  throw new Error(`Telegram webhook registration failed after ${maxAttempts} attempts: ${lastError?.message || "unknown network error"}`);
}

let subdomain = await readSubdomain();
if (!subdomain) {
  // Stable account-derived name avoids asking the user to choose a public hostname.
  const candidate = `untraced-${accountId.slice(0, 8).toLowerCase()}`;
  const response = await fetch(apiBase, {
    method: "PUT",
    headers,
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
await fetchTelegramWithRetry(`https://api.telegram.org/bot${token}/setWebhook`, {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify({
    url: workerUrl,
    secret_token: secret,
    allowed_updates: ["message", "callback_query"],
    drop_pending_updates: false
  })
});
console.log("Telegram webhook registered:", workerUrl);
