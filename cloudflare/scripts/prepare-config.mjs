import { writeFile } from "node:fs/promises";
const accountId = process.env.CLOUDFLARE_ACCOUNT_ID;
const apiToken = process.env.CLOUDFLARE_API_TOKEN;
if (!accountId || !apiToken) throw new Error("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are required.");
const base = `https://api.cloudflare.com/client/v4/accounts/${accountId}/d1/database`;
const headers = { authorization: `Bearer ${apiToken}`, "content-type": "application/json" };
async function api(url, options = {}) {
  const response = await fetch(url, { ...options, headers: { ...headers, ...(options.headers || {}) } });
  const body = await response.json();
  if (!response.ok || !body.success) throw new Error(body.errors?.map((item) => item.message).join("; ") || `Cloudflare API HTTP ${response.status}`);
  return body.result;
}
const databases = await api(`${base}?name=untraced-telegram-projects&per_page=100`);
let database = databases.find((item) => item.name === "untraced-telegram-projects");
if (!database) database = await api(base, { method: "POST", body: JSON.stringify({ name: "untraced-telegram-projects" }) });
if (!database.uuid) throw new Error("Cloudflare did not return the D1 database ID.");
const config = {
  "$schema": "node_modules/wrangler/config-schema.json",
  name: "untraced-telegram-control",
  main: "src/index.js",
  compatibility_date: "2026-12-01",
  observability: { enabled: true },
  ai: { binding: "AI" },
  browser: { binding: "BROWSER" },
  d1_databases: [{ binding: "DB", database_name: "untraced-telegram-projects", database_id: database.uuid, migrations_dir: "migrations" }],
  services: [{ binding: "IMAGE_WORKER", service: "untraced-image-engine" }],
  workflows: [{ name: "untraced-telegram-update", binding: "TELEGRAM_WORKFLOW", class_name: "TelegramUpdateWorkflow" }],
  triggers: { crons: ["* * * * *"] }
};
await writeFile(new URL("../wrangler.jsonc", import.meta.url), JSON.stringify(config, null, 2) + "\n");
const imageWorkerConfig = {
  "$schema": "node_modules/wrangler/config-schema.json",
  name: "untraced-image-engine",
  main: "src/image-worker.js",
  compatibility_date: "2026-12-01",
  observability: { enabled: true },
  workers_dev: false,
  ai: { binding: "AI" }
};
await writeFile(new URL("../image-worker.wrangler.jsonc", import.meta.url), JSON.stringify(imageWorkerConfig, null, 2) + "\n");
console.log("Prepared main and dedicated image Worker configs with D1 database:", database.uuid);
