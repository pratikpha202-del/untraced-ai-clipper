import { writeFile } from "node:fs/promises";
const accountId = process.env.CLOUDFLARE_ACCOUNT_ID;
const apiToken = process.env.CLOUDFLARE_API_TOKEN;
if (!accountId || !apiToken) throw new Error("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are required.");
const base = `https://api.cloudflare.com/client/v4/accounts/${accountId}/storage/kv/namespaces`;
const headers = { authorization: `Bearer ${apiToken}`, "content-type": "application/json" };
async function api(url, options = {}) {
  const response = await fetch(url, { ...options, headers: { ...headers, ...(options.headers || {}) } });
  const body = await response.json();
  if (!response.ok || !body.success) throw new Error(body.errors?.map((item) => item.message).join("; ") || `Cloudflare API HTTP ${response.status}`);
  return body.result;
}
const namespaces = await api(`${base}?per_page=100`);
let namespace = namespaces.find((item) => item.title === "UNTRACED_TELEGRAM_PROJECTS");
if (!namespace) namespace = await api(base, { method: "POST", body: JSON.stringify({ title: "UNTRACED_TELEGRAM_PROJECTS" }) });
const config = {
  "$schema": "node_modules/wrangler/config-schema.json",
  name: "untraced-telegram-control",
  main: "src/index.js",
  compatibility_date: "2026-12-01",
  observability: { enabled: true },
  kv_namespaces: [{ binding: "PROJECTS", id: namespace.id }],
  workflows: [{ name: "untraced-telegram-update", binding: "TELEGRAM_WORKFLOW", class_name: "TelegramUpdateWorkflow" }]
};
await writeFile(new URL("../wrangler.jsonc", import.meta.url), JSON.stringify(config, null, 2) + "\n");
console.log("Prepared Wrangler config with KV namespace:", namespace.id);
