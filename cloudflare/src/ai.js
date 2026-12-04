const GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models";
const GROQ_API = "https://api.groq.com/openai/v1/chat/completions";
const OPENAI_API = "https://api.openai.com/v1/chat/completions";

export function providerOrder(env = {}) {
  const configured = String(env.AI_PROVIDER_ORDER || "gemini,groq").split(",").map((v) => v.trim().toLowerCase()).filter((v) => ["gemini", "groq", "openai"].includes(v));
  return [...new Set(configured)];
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
async function callOpenAI(env, prompt, maxOutputTokens = 4600, jsonMode = false) {
  if (!env.OPENAI_API_KEY) throw Object.assign(new Error("OpenAI API key not configured"), { provider: "openai", httpStatus: 401 });
  const model = env.OPENAI_TEXT_MODEL || "gpt-4.1-mini";
  const response = await fetch(OPENAI_API, {
    method: "POST",
    headers: { authorization: `Bearer ${env.OPENAI_API_KEY}`, "content-type": "application/json" },
    body: JSON.stringify({
      model,
      messages: [{ role: "user", content: prompt }],
      max_completion_tokens: maxOutputTokens,
      ...(jsonMode ? { response_format: { type: "json_object" } } : {})
    })
  });
  let body = {}; try { body = await response.json(); } catch {}
  const usage = {
    model,
    prompt_tokens: Number(body?.usage?.prompt_tokens || 0),
    output_tokens: Number(body?.usage?.completion_tokens || 0),
    total_tokens: Number(body?.usage?.total_tokens || 0)
  };
  if (!response.ok) {
    const error = new Error(body?.error?.message || `OpenAI HTTP ${response.status}`);
    error.provider = "openai";
    error.httpStatus = response.status;
    error.usage = usage;
    error.retryAfter = response.headers.get("retry-after");
    throw error;
  }
  const text = String(body?.choices?.[0]?.message?.content || "").trim();
  if (!text) throw Object.assign(new Error("OpenAI returned an empty response (temporary provider failure)"), { provider: "openai", httpStatus: 503, retryAfter: "1", usage });
  return { text, usage, provider: "openai" };
}
async function callGemini(env, prompt, maxOutputTokens = 4600, jsonMode = false) {
  if (!env.GOOGLE_API_KEY) throw Object.assign(new Error("Gemini key not configured"), { provider: "gemini", httpStatus: 401 });
  const model = env.GEMINI_TEXT_MODEL || "gemini-3.8-flash";
  const url = new URL(`${GEMINI_API}/${encodeURIComponent(model)}:generateContent`);
  url.searchParams.set("key", env.GOOGLE_API_KEY);
  const response = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { temperature: 0.35, maxOutputTokens, ...(jsonMode ? { responseMimeType: "application/json" } : {}) } } ) });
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
async function callGroq(env, prompt, maxOutputTokens = 4600, jsonMode = false) {
  if (!env.GROQ_API_KEY) throw Object.assign(new Error("Groq key not configured"), { provider: "groq", httpStatus: 401 });
  const model = groqModelFor(env, jsonMode);
  const response = await fetch(GROQ_API, { method: "POST", headers: { authorization: `Bearer ${env.GROQ_API_KEY}`, "content-type": "application/json" }, body: JSON.stringify({ model, messages: [{ role: "user", content: prompt }], temperature: 0.35, max_tokens: maxOutputTokens, ...(jsonMode ? { response_format: { type: "json_object" } } : {}) }) });
  let body = {}; try { body = await response.json(); } catch {}
  const usage = metricsFromGroq(body, model);
  if (!response.ok) {
    const error = new Error(providerErrorMessage(body, `Groq HTTP ${response.status}`));
    error.provider = "groq"; error.httpStatus = response.status; error.usage = usage;
    error.retryAfter = response.headers.get("retry-after") || response.headers.get("x-ratelimit-reset-requests") || retryHintFromMessage(error.message);
    throw error;
  }
  const text = String(body?.choices?.[0]?.message?.content || "").trim();
  if (!text) throw Object.assign(new Error("Groq returned an empty response (temporary provider failure)"), { provider: "groq", httpStatus: 503, retryAfter: "1", usage });
  return { text, usage, provider: "groq" };
}
async function readCooldown(env, provider) {
  const row = await env.DB.prepare("SELECT cooldown_until FROM ai_provider_health WHERE provider = ?").bind(provider).first();
  return row?.cooldown_until && Date.parse(row.cooldown_until) > Date.now() ? row.cooldown_until : null;
}
async function setProviderHealth(env, provider, cooldownUntil, status, message) {
  await env.DB.prepare(`INSERT INTO ai_provider_health (provider,cooldown_until,last_status,last_error,updated_at) VALUES (?,?,?,?,?)
    ON CONFLICT(provider) DO UPDATE SET cooldown_until=excluded.cooldown_until,last_status=excluded.last_status,last_error=excluded.last_error,updated_at=excluded.updated_at`)
    .bind(provider, cooldownUntil, status, String(message || "").slice(0, 500), new Date().toISOString()).run();
}
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function generateWithFallback(env, prompt, {
  minWords = 0,
  maxOutputTokens = 4600,
  maxAutoWaitMs = 300000,
  maxRetryRounds = 8,
  jsonMode = false,
  onWait = async () => {}
} = {}) {
  const configured = providerOrder(env).filter((provider) =>
    provider === "gemini" ? Boolean(env.GOOGLE_API_KEY) : provider === "groq" ? Boolean(env.GROQ_API_KEY) : Boolean(env.OPENAI_API_KEY)
  );
  if (!configured.length) throw new Error("No configured AI provider is available. Add GOOGLE_API_KEY and/or GROQ_API_KEY; OpenAI is optional and requires OPENAI_API_KEY plus AI_PROVIDER_ORDER including openai.");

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
          : provider === "groq" ? await callGroq(env, prompt, maxOutputTokens, jsonMode) : await callOpenAI(env, prompt, maxOutputTokens, jsonMode);
        if (minWords > 0 && result.text.split(/\s+/).filter(Boolean).length < minWords) {
          const error = new Error(`${provider} returned a short response`);
          error.provider = provider; error.httpStatus = 502; error.usage = result.usage;
          throw error;
        }
        await setProviderHealth(env, provider, null, "success", "");
        return result;
      } catch (error) {
        const cooldown = cooldownFor(Number(error.httpStatus || 0), error.retryAfter);
        await setProviderHealth(env, provider, cooldown, error.httpStatus || 0, error.message);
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
    const waitMs = Math.max(0, earliest - Date.now() + 250);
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
