import { recordUsage } from "./usage.js";
const GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models";
const GROQ_API = "https://api.groq.com/openai/v1/chat/completions";
const OPENROUTER_API = "https://openrouter.ai/api/v1/chat/completions";
const SAMBANOVA_API = "https://api.sambanova.ai/v1/chat/completions";
const SUPPORTED_PROVIDERS = ["gemini", "groq", "openrouter", "sambanova", "cloudflare"];

export function providerOrder(env = {}) {
  // Respect the configured order first. Then append only providers whose
  // credentials/bindings actually exist, so a partial provider outage does not
  // strand a saved Reel when another free fallback is already connected.
  // Workers AI stays last to preserve its daily budget for visual workloads.
  const configured = String(env.AI_PROVIDER_ORDER || "gemini,groq,openrouter,sambanova")
    .split(",").map((v) => v.trim().toLowerCase())
    .filter((v) => SUPPORTED_PROVIDERS.includes(v));
  const availableFallbacks = ["openrouter", "sambanova", "cloudflare"]
    .filter((provider) => isProviderConfigured(env, provider));
  return [...new Set([...configured, ...availableFallbacks])];
}

export function requestTimeoutMs(env = {}) {
  const configured = Number(env.AI_REQUEST_TIMEOUT_MS || 60000);
  return Number.isFinite(configured) ? Math.min(120000, Math.max(1000, configured)) : 60000;
}

export function isProviderConfigured(env = {}, provider) {
  if (provider === "gemini") return Boolean(env.GOOGLE_API_KEY);
  if (provider === "groq") return Boolean(env.GROQ_API_KEY);
  if (provider === "openrouter") return Boolean(env.OPENROUTER_API_KEY);
  if (provider === "sambanova") return Boolean(env.SAMBANOVA_API_KEY);
  if (provider === "cloudflare") return Boolean(env.AI && typeof env.AI.run === "function");
  return false;
}
export function parseRetryDelay(value, fallbackMs = 60 * 60 * 1000, now = Date.now()) {
  if (!value) return fallbackMs;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds >= 0) return Math.max(1000, seconds * 1000);
  const date = Date.parse(value);
  if (Number.isFinite(date)) return Math.max(1000, date - now);
  const duration = String(value).match(/^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?$/i);
  if (duration && duration[0]) return Math.max(1000, (Number(duration[1] || 0) * 3600 + Number(duration[2] || 0) * 60 + Number(duration[3] || 0)) * 1000);
  return fallbackMs;
}
export function retryHintFromMessage(message) {
  const match = String(message || "").match(/(?:try again in|retry after)\s+(\d+(?:\.\d+)?\s*(?:ms|s|m|h)(?:\s*\d+(?:\.\d+)?\s*(?:ms|s|m|h))?)/i);
  return match ? match[1].replace(/\s+/g, "") : null;
}
export function cooldownFor(status, retryAfter, now = Date.now()) {
  // Only transient provider failures should block a provider. Permanent 4xx
  // request/validation errors (for example Groq failed_generation JSON errors)
  // must not create a multi-hour cooldown that hides a fixable prompt/model issue.
  if (status !== 429 && !(status >= 500 || status === 0)) return null;
  const fallback = status === 429 ? 60 * 1000 : 30 * 1000;
  return new Date(now + parseRetryDelay(retryAfter, fallback, now)).toISOString();
}
function metricsFromGemini(body, model) {
  const usage = body?.usageMetadata || {};
  return { model, prompt_tokens: Number(usage.promptTokenCount || 0), output_tokens: Number(usage.candidatesTokenCount || 0), total_tokens: Number(usage.totalTokenCount || 0) };
}
export function providerErrorMessage(body, fallback) {
  const message = String(body?.error?.message || fallback || "Unknown provider error");
  const failedGeneration = body?.error?.failed_generation;
  if (failedGeneration == null || failedGeneration === "") return message;
  const detail = typeof failedGeneration === "string" ? failedGeneration : JSON.stringify(failedGeneration);
  return `${message} | failed_generation: ${detail.slice(0, 300)}`;
}
function metricsFromGroq(body, model) {
  const usage = body?.usage || {};
  return { model, prompt_tokens: Number(usage.prompt_tokens || 0), output_tokens: Number(usage.completion_tokens || 0), total_tokens: Number(usage.total_tokens || 0) };
}
async function callGemini(env, prompt, maxOutputTokens = 4600, jsonMode = false) {
  if (!env.GOOGLE_API_KEY) throw Object.assign(new Error("Gemini key not configured"), { provider: "gemini", httpStatus: 401 });
  const model = env.GEMINI_TEXT_MODEL || "gemini-3.8-flash";
  const url = new URL(`${GEMINI_API}/${encodeURIComponent(model)}:generateContent`);
  url.searchParams.set("key", env.GOOGLE_API_KEY);
  const response = await fetch(url, { signal: AbortSignal.timeout(requestTimeoutMs(env)), method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { temperature: 0.35, maxOutputTokens, ...(jsonMode ? { responseMimeType: "application/json" } : {}) } } ) });
  let body = {}; try { body = await response.json(); } catch {}
  const usage = metricsFromGemini(body, model);
  if (!response.ok) {
    const error = new Error(body?.error?.message || `Gemini HTTP ${response.status}`);
    error.provider = "gemini"; error.httpStatus = response.status; error.usage = usage;
    error.retryAfter = body?.error?.details?.find?.((v) => v?.retryDelay)?.retryDelay || response.headers.get("retry-after");
    if (!error.retryAfter && /quota.*exceed|exceeded.*quota|free.?tier.*quota/i.test(error.message)) error.retryAfter = "30m";
    throw error;
  }
  const text = (body?.candidates?.[0]?.content?.parts || []).map((part) => part.text || "").join("").trim();
  if (!text) throw Object.assign(new Error("Gemini returned an empty response (temporary provider failure)"), { provider: "gemini", httpStatus: 503, retryAfter: "1", usage });
  return { text, usage, provider: "gemini" };
}
export function groqModelFor(env = {}, jsonMode = false) {
  const requested = jsonMode ? (env.GROQ_JSON_MODEL || "openai/gpt-oss-120b") : (env.GROQ_TEXT_MODEL || "openai/gpt-oss-120b");
  // Groq shut down llama-3.3-70b-versatile on 2026-08-16. Normalize stale
  // dashboard overrides as well as the default to its documented replacement.
  if (requested === "llama-3.3-70b-versatile") return "openai/gpt-oss-120b";
  return requested;
}
async function callGroq(env, prompt, maxOutputTokens = 4600, jsonMode = false, strictJsonMode = jsonMode) {
  if (!env.GROQ_API_KEY) throw Object.assign(new Error("Groq key not configured"), { provider: "groq", httpStatus: 401 });
  const model = groqModelFor(env, jsonMode);
  const response = await fetch(GROQ_API, { signal: AbortSignal.timeout(requestTimeoutMs(env)), method: "POST", headers: { authorization: `Bearer ${env.GROQ_API_KEY}`, "content-type": "application/json" }, body: JSON.stringify({ model, messages: [{ role: "user", content: prompt }], temperature: 0.35, max_tokens: maxOutputTokens, ...(strictJsonMode ? { response_format: { type: "json_object" } } : {}) }) });
  let body = {}; try { body = await response.json(); } catch {}
  const usage = metricsFromGroq(body, model);
  if (!response.ok) {
    const error = new Error(providerErrorMessage(body, `Groq HTTP ${response.status}`));
    error.provider = "groq"; error.httpStatus = response.status; error.usage = usage;
    error.retryAfter = response.headers.get("retry-after") || response.headers.get("x-ratelimit-reset-tokens") || response.headers.get("x-ratelimit-reset-requests") || retryHintFromMessage(error.message);
    throw error;
  }
  const text = String(body?.choices?.[0]?.message?.content || "").trim();
  if (!text) throw Object.assign(new Error("Groq returned an empty response (temporary provider failure)"), { provider: "groq", httpStatus: 503, retryAfter: "1", usage });
  return { text, usage, provider: "groq" };
}
async function callOpenAICompatible(env, provider, endpoint, apiKey, model, prompt, maxOutputTokens, jsonMode, extraHeaders = {}) {
  if (!apiKey) throw Object.assign(new Error(provider + " key not configured"), { provider, httpStatus: 401 });
  const response = await fetch(endpoint, {
    signal: AbortSignal.timeout(requestTimeoutMs(env)),
    method: "POST",
    headers: { authorization: "Bearer " + apiKey, "content-type": "application/json", ...extraHeaders },
    body: JSON.stringify({
      model,
      messages: [{ role: "user", content: prompt }],
      temperature: 0.35,
      max_tokens: maxOutputTokens,
      ...(jsonMode ? { response_format: { type: "json_object" } } : {})
    })
  });
  let body = {}; try { body = await response.json(); } catch {}
  const usage = metricsFromGroq(body, model);
  if (!response.ok) {
    const error = new Error(providerErrorMessage(body, provider + " HTTP " + response.status));
    error.provider = provider; error.httpStatus = response.status; error.usage = usage;
    error.retryAfter = response.headers.get("retry-after") || response.headers.get("x-ratelimit-reset-tokens") || retryHintFromMessage(error.message);
    throw error;
  }
  const text = String(body?.choices?.[0]?.message?.content || "").trim();
  if (!text) throw Object.assign(new Error(provider + " returned an empty response (temporary provider failure)"), { provider, httpStatus: 503, retryAfter: "1", usage });
  return { text, usage, provider };
}

async function callOpenRouter(env, prompt, maxOutputTokens, jsonMode) {
  const model = env.OPENROUTER_TEXT_MODEL || "openrouter/free";
  if (model !== "openrouter/free" && !model.endsWith(":free")) {
    throw Object.assign(new Error("OpenRouter is restricted to explicitly free models ending in :free."), { provider: "openrouter", httpStatus: 400 });
  }
  return callOpenAICompatible(env, "openrouter", OPENROUTER_API, env.OPENROUTER_API_KEY, model, prompt, maxOutputTokens, jsonMode, {
    "HTTP-Referer": env.OPENROUTER_SITE_URL || "https://untraced.ai",
    "X-Title": "UNTRACED AI STUDIO"
  });
}

async function callSambaNova(env, prompt, maxOutputTokens, jsonMode) {
  const model = env.SAMBANOVA_TEXT_MODEL || "gpt-oss-120b";
  return callOpenAICompatible(env, "sambanova", SAMBANOVA_API, env.SAMBANOVA_API_KEY, model, prompt, maxOutputTokens, jsonMode);
}

async function callCloudflare(env, prompt, maxOutputTokens, jsonMode) {
  if (!isProviderConfigured(env, "cloudflare")) {
    throw Object.assign(new Error("Cloudflare Workers AI binding is not configured"), { provider: "cloudflare", httpStatus: 401 });
  }
  const model = env.CLOUDFLARE_TEXT_MODEL || "@cf/meta/llama-3.1-8b-instruct";
  let body;
  try {
    body = await env.AI.run(model, {
      messages: [{ role: "user", content: prompt }],
      max_tokens: maxOutputTokens,
      temperature: 0.35,
      ...(jsonMode ? { response_format: { type: "json_object" } } : {})
    });
  } catch (cause) {
    const error = new Error("Cloudflare Workers AI: " + String(cause?.message || cause));
    error.provider = "cloudflare"; error.httpStatus = Number(cause?.status || 503);
    error.retryAfter = cause?.retryAfter || null;
    throw error;
  }
  const text = String(body?.response || body?.result?.response || "").trim();
  const usage = {
    model,
    prompt_tokens: Number(body?.usage?.prompt_tokens || 0),
    output_tokens: Number(body?.usage?.completion_tokens || body?.usage?.output_tokens || 0),
    total_tokens: Number(body?.usage?.total_tokens || 0)
  };
  if (!text) throw Object.assign(new Error("Cloudflare Workers AI returned an empty response"), { provider: "cloudflare", httpStatus: 503, retryAfter: "1", usage });
  return { text, usage, provider: "cloudflare" };
}

async function readCooldown(env, provider) {
  const row = await env.DB.prepare("SELECT cooldown_until, last_error FROM ai_provider_health WHERE provider = ?").bind(provider).first();
  // A short Gemini completion is a content-quality failure, not provider
  // unavailability. Ignore legacy cooldowns created by earlier versions for
  // this exact condition so Gemini can be retried immediately.
  if (provider === "gemini" && /gemini returned a short response/i.test(String(row?.last_error || ""))) return null;
  return row?.cooldown_until && Date.parse(row.cooldown_until) > Date.now() ? row.cooldown_until : null;
}
async function setProviderHealth(env, provider, cooldownUntil, status, message) {
  await env.DB.prepare(`INSERT INTO ai_provider_health (provider,cooldown_until,last_status,last_error,updated_at) VALUES (?,?,?,?,?)
    ON CONFLICT(provider) DO UPDATE SET cooldown_until=excluded.cooldown_until,last_status=excluded.last_status,last_error=excluded.last_error,updated_at=excluded.updated_at`)
    .bind(provider, cooldownUntil, status, String(message || "").slice(0, 500), new Date().toISOString()).run();
}
async function recordProviderAttempt(env, provider, resultOrError, status) {
  const usage = resultOrError?.usage || {};
  await recordUsage(env, {
    request_id: crypto.randomUUID(),
    user_id: "system",
    project_id: null,
    model: provider + ":" + String(usage.model || "unknown"),
    usage_type: "provider_attempt",
    status,
    prompt_tokens: usage.prompt_tokens || 0,
    output_tokens: usage.output_tokens || 0,
    total_tokens: usage.total_tokens || 0,
    error_code: status === "failed" ? String(resultOrError?.httpStatus || resultOrError?.code || "provider_error") : null
  });
}
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function generateWithFallback(env, prompt, {
  minWords = 0,
  maxOutputTokens = 4600,
  maxAutoWaitMs = 300000,
  maxRetryRounds = 8,
  jsonMode = false,
  // Groq's server-side JSON validator has been rejecting otherwise repairable
  // scene outputs with failed_generation errors. Keep local JSON validation as
  // the source of truth and make Groq strict mode an explicit opt-in.
  groqJsonMode = false,
  onWait = async () => {}
} = {}) {
  const configured = providerOrder(env).filter((provider) => isProviderConfigured(env, provider));
  if (!configured.length) throw new Error("No free AI provider is configured. Add credentials/bindings for at least one provider in AI_PROVIDER_ORDER.");

  const failures = [];
  const failedUsage = { prompt_tokens: 0, output_tokens: 0, total_tokens: 0 };
  let totalWaitMs = 0;

  for (let round = 0; round < maxRetryRounds; round += 1) {
    const available = [];
    const cooling = [];
    for (const provider of configured) {
      const cooldown = await readCooldown(env, provider);
      if (cooldown) cooling.push({ provider, cooldown });
      else available.push(provider);
    }

    for (const provider of available) {
      try {
        const result = provider === "gemini"
          ? await callGemini(env, prompt, maxOutputTokens, jsonMode)
          : provider === "groq"
            ? await callGroq(env, prompt, maxOutputTokens, jsonMode, groqJsonMode)
            : provider === "openrouter"
              ? await callOpenRouter(env, prompt, maxOutputTokens, jsonMode)
              : provider === "sambanova"
                ? await callSambaNova(env, prompt, maxOutputTokens, jsonMode)
                : await callCloudflare(env, prompt, maxOutputTokens, jsonMode);
        if (minWords > 0 && result.text.split(/\s+/).filter(Boolean).length < minWords) {
          const error = new Error(`${provider} returned a short response`);
          // Do not cooldown a provider for a short/low-quality completion.
          // Continue fallback rotation, but keep provider health available.
          error.provider = provider; error.httpStatus = 200; error.usage = result.usage;
          throw error;
        }
        await setProviderHealth(env, provider, null, "success", "");
        await recordProviderAttempt(env, provider, result, "success");
        return result;
      } catch (error) {
        if (error?.name === "TimeoutError" || error?.name === "AbortError") {
          error = Object.assign(new Error(`${provider} request timed out after ${requestTimeoutMs(env)}ms`), {
            name: "ProviderTimeoutError", provider, httpStatus: 504, retryAfter: "2s"
          });
        }
        const cooldown = cooldownFor(Number(error.httpStatus || 0), error.retryAfter);
        await setProviderHealth(env, provider, cooldown, error.httpStatus || 0, error.message);
        await recordProviderAttempt(env, provider, error, "failed");
        if (error.usage) {
          failedUsage.prompt_tokens += Number(error.usage.prompt_tokens || 0);
          failedUsage.output_tokens += Number(error.usage.output_tokens || 0);
          failedUsage.total_tokens += Number(error.usage.total_tokens || 0);
        }
        failures.push(`${provider}: ${error.message}`);
      }
    }

    const refreshedCooling = [];
    for (const provider of configured) {
      const cooldown = await readCooldown(env, provider);
      if (cooldown) refreshedCooling.push({ provider, cooldown });
    }
    if (!refreshedCooling.length || round === maxRetryRounds - 1) break;

    const earliest = Math.min(...refreshedCooling.map((item) => Date.parse(item.cooldown)));
    const waitMs = Math.max(0, earliest - Date.now() + 1000 + Math.floor(Math.random() * 500));
    if (waitMs <= 0) continue;
    if (totalWaitMs + waitMs > maxAutoWaitMs) break;

    const providerNames = refreshedCooling
      .filter((item) => Date.parse(item.cooldown) === earliest)
      .map((item) => item.provider)
      .join(", ");
    await onWait(waitMs, providerNames);
    await sleep(waitMs);
    totalWaitMs += waitMs;
  }

  const cooling = [];
  for (const provider of configured) {
    const cooldown = await readCooldown(env, provider);
    if (cooldown) cooling.push(`${provider} cooling until ${cooldown}`);
  }
  const detail = [...new Set([...failures, ...cooling])].join("; ");
  const error = new Error(`AI providers unavailable after automatic retry. ${detail || "Please retry shortly."}`);
  if (failedUsage.total_tokens) error.usage = { model: "provider_rotation", ...failedUsage };
  error.provider = "provider_rotation";
  error.retryAfter = cooling[0] || null;
  throw error;
}
