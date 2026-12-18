import test from "node:test";
import assert from "node:assert/strict";
import { cooldownFor, groqModelFor, isProviderConfigured, parseRetryDelay, providerErrorMessage, providerOrder, requestTimeoutMs, retryHintFromMessage } from "../src/ai.js";

test("includes Groq failed_generation details in actionable provider errors", () => {
  assert.equal(providerErrorMessage({ error: { message: "Failed to generate JSON.", failed_generation: "missing required field" } }, "fallback"), "Failed to generate JSON. | failed_generation: missing required field");
  assert.equal(providerErrorMessage({ error: { message: "Bad request" } }, "fallback"), "Bad request");
});

test("Groq JSON generation uses the supported GPT-OSS replacement, including stale overrides", () => {
  assert.equal(groqModelFor({}, true), "openai/gpt-oss-120b");
  assert.equal(groqModelFor({ GROQ_JSON_MODEL: "llama-3.3-70b-versatile" }, true), "openai/gpt-oss-120b");
  assert.equal(groqModelFor({ GROQ_JSON_MODEL: "qwen/qwen3.8-27b" }, true), "qwen/qwen3.8-27b");
});

test("provider order includes the free fallback adapters and removes duplicates", () => {
  assert.deepEqual(providerOrder({}), ["gemini", "groq", "openrouter", "sambanova"]);
  assert.deepEqual(providerOrder({ AI_PROVIDER_ORDER: "groq,openrouter,gemini,groq,unknown,sambanova" }), ["groq", "openrouter", "gemini", "sambanova"]);
});

test("provider configuration requires its own key or Workers AI binding", () => {
  assert.equal(isProviderConfigured({ GOOGLE_API_KEY: "g" }, "gemini"), true);
  assert.equal(isProviderConfigured({ GROQ_API_KEY: "g" }, "groq"), true);
  assert.equal(isProviderConfigured({ OPENROUTER_API_KEY: "o" }, "openrouter"), true);
  assert.equal(isProviderConfigured({ SAMBANOVA_API_KEY: "s" }, "sambanova"), true);
  assert.equal(isProviderConfigured({ AI: { run() {} } }, "cloudflare"), true);
  assert.equal(isProviderConfigured({}, "cloudflare"), false);
  assert.equal(isProviderConfigured({}, "unknown"), false);
});

test("OpenRouter refuses paid model IDs even when a key is configured", async () => {
  const { generateWithFallback } = await import("../src/ai.js");
  const db = { prepare() { return { bind() { return { async first() { return null; }, async run() { return {}; } }; } }; } };
  await assert.rejects(
    generateWithFallback({ DB: db, OPENROUTER_API_KEY: "test", OPENROUTER_TEXT_MODEL: "paid-model", AI_PROVIDER_ORDER: "openrouter" }, "test", { maxRetryRounds: 1 }),
    /restricted to explicitly free models/
  );
});
test("retry delay accepts seconds, HTTP dates, and provider duration strings", () => {
  const now = Date.parse("2026-12-01T00:00:00.000Z");
  assert.equal(parseRetryDelay("30", 1000, now), 30000);
  assert.equal(parseRetryDelay("2m15s", 1000, now), 135000);
  assert.equal(parseRetryDelay("2026-12-01T00:02:00.000Z", 1000, now), 120000);
});
test("provider cooldown uses bounded fallback windows", () => {
  const now = Date.parse("2026-12-01T00:00:00.000Z");
  assert.equal(cooldownFor(429, null, now), "2026-12-01T00:01:00.000Z");
  assert.equal(cooldownFor(503, null, now), "2026-12-01T00:00:30.000Z");
  assert.equal(cooldownFor(401, null, now), null);
  assert.equal(cooldownFor(400, null, now), null);
});

test("extracts short retry hints from Groq rate-limit messages", () => {
  assert.equal(retryHintFromMessage("Please try again in 2.9175s."), "2.9175s");
  assert.equal(retryHintFromMessage("Rate limit. Retry after 1m 2s"), "1m2s");
  assert.equal(retryHintFromMessage("No retry hint"), null);
});
test("uses provider retry hint instead of a one-hour 429 cooldown", () => {
  const now = Date.parse("2026-12-01T00:00:00.000Z");
  assert.equal(cooldownFor(429, retryHintFromMessage("Please try again in 2.9175s."), now), "2026-12-01T00:00:02.917Z");
});

test("automatic retry waits for a provider cooldown then retries", async () => {
  const { generateWithFallback } = await import("../src/ai.js");
  const health = new Map();
  const db = {
    prepare(sql) {
      return {
        bind(...values) {
          return {
            async first() {
              const provider = values[0];
              return health.has(provider) ? { cooldown_until: health.get(provider).cooldown_until } : null;
            },
            async run() {
              const [provider, cooldown_until, last_status, last_error, updated_at] = values;
              health.set(provider, { cooldown_until, last_status, last_error, updated_at });
              return {};
            }
          };
        }
      };
    }
  };
  let calls = 0;
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    calls += 1;
    if (calls === 1) return new Response(JSON.stringify({ error: { message: "Rate limit. Please try again in 1s." } }), { status: 429, headers: { "content-type": "application/json" } });
    return new Response(JSON.stringify({ choices: [{ message: { content: "retry succeeded" } }], usage: { prompt_tokens: 10, completion_tokens: 2, total_tokens: 12 } }), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const result = await generateWithFallback({ DB: db, GROQ_API_KEY: "test", AI_PROVIDER_ORDER: "groq" }, "test prompt", { maxOutputTokens: 100, maxAutoWaitMs: 5000 });
    assert.equal(result.text, "retry succeeded");
    assert.equal(calls, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});


test("retries a transient empty Groq response instead of cooling it for a long outage", async () => {
  const { generateWithFallback } = await import("../src/ai.js");
  const health = new Map();
  const db = {
    prepare(sql) {
      return { bind(...values) {
        return {
          async first() { const row = health.get(values[0]); return row ? { cooldown_until: row.cooldown_until } : null; },
          async run() { const [provider, cooldown_until, last_status, last_error, updated_at] = values; health.set(provider, { cooldown_until, last_status, last_error, updated_at }); return {}; }
        };
      }};
    }
  };
  let calls = 0;
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    calls += 1;
    if (calls === 1) return new Response(JSON.stringify({ choices: [{ message: { content: "" } }] }), { status: 200, headers: { "content-type": "application/json" } });
    return new Response(JSON.stringify({ choices: [{ message: { content: "recovered response" } }], usage: { prompt_tokens: 3, completion_tokens: 2, total_tokens: 5 } }), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const result = await generateWithFallback({ DB: db, GROQ_API_KEY: "test", AI_PROVIDER_ORDER: "groq" }, "test", { maxOutputTokens: 50, maxAutoWaitMs: 5000, maxRetryRounds: 3 });
    assert.equal(result.text, "recovered response");
    assert.equal(calls, 2);
  } finally { globalThis.fetch = originalFetch; }
});

test("requests strict JSON output from Groq only when explicitly enabled", async () => {
  const { generateWithFallback } = await import("../src/ai.js");
  const health = new Map();
  const db = { prepare() { return { bind(...values) { return {
    async first() { const row = health.get(values[0]); return row ? { cooldown_until: row.cooldown_until } : null; },
    async run() { const [provider, cooldown_until, last_status, last_error, updated_at] = values; health.set(provider, { cooldown_until, last_status, last_error, updated_at }); return {}; }
  }; } }; } };
  const originalFetch = globalThis.fetch;
  let requestBody;
  globalThis.fetch = async (_url, options) => {
    requestBody = JSON.parse(options.body);
    return new Response(JSON.stringify({ choices: [{ message: { content: '{"scenes":[]}' } }], usage: { prompt_tokens: 5, completion_tokens: 3, total_tokens: 8 } }), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const result = await generateWithFallback({ DB: db, GROQ_API_KEY: "test", AI_PROVIDER_ORDER: "groq" }, "Return JSON", { jsonMode: true, groqJsonMode: true, maxOutputTokens: 200 });
    assert.equal(result.text, '{"scenes":[]}');
    assert.deepEqual(requestBody.response_format, { type: "json_object" });
    assert.equal(requestBody.model, "openai/gpt-oss-120b");
    assert.equal(requestBody.temperature, 0.35);
  } finally { globalThis.fetch = originalFetch; }
});


test("scene JSON mode bypasses Groq server-side validator by default", async () => {
  const { generateWithFallback } = await import("../src/ai.js");
  const health = new Map();
  const db = { prepare() { return { bind(...values) { return {
    async first() { const row = health.get(values[0]); return row ? { cooldown_until: row.cooldown_until } : null; },
    async run() { const [provider, cooldown_until, last_status, last_error, updated_at] = values; health.set(provider, { cooldown_until, last_status, last_error, updated_at }); return {}; }
  }; } }; } };
  const originalFetch = globalThis.fetch;
  let requestBody;
  globalThis.fetch = async (_url, options) => {
    requestBody = JSON.parse(options.body);
    return new Response(JSON.stringify({ choices: [{ message: { content: 'prefix {"scenes":[{"scene":21,"image_prompt":"A cinematic frame"}]} suffix' } }], usage: { prompt_tokens: 5, completion_tokens: 12, total_tokens: 17 } }), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const result = await generateWithFallback(
      { DB: db, GROQ_API_KEY: "test", GROQ_JSON_MODEL: "openai/gpt-oss-120b", AI_PROVIDER_ORDER: "groq" },
      "Return one JSON object",
      { jsonMode: true, maxOutputTokens: 200 }
    );
    assert.match(result.text, /"scene":21/);
    assert.equal(requestBody.model, "openai/gpt-oss-120b");
    assert.equal(requestBody.response_format, undefined);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Cloudflare Workers AI adapter is used when its binding is configured", async () => {
  const { generateWithFallback } = await import("../src/ai.js");
  const health = new Map();
  const db = { prepare() { return { bind(...values) { return {
    async first() { const row = health.get(values[0]); return row ? { cooldown_until: row.cooldown_until } : null; },
    async run() { const [provider, cooldown_until, last_status, last_error, updated_at] = values; health.set(provider, { cooldown_until, last_status, last_error, updated_at }); return {}; }
  }; } }; } };
  let modelSeen = "";
  const env = {
    DB: db,
    AI_PROVIDER_ORDER: "cloudflare",
    CLOUDFLARE_TEXT_MODEL: "@cf/meta/llama-3.1-8b-instruct",
    AI: { async run(model, options) { modelSeen = model; assert.equal(options.messages[0].content, "hello"); return { response: "hello from Workers AI", usage: { prompt_tokens: 2, completion_tokens: 3, total_tokens: 5 } }; } }
  };
  const result = await generateWithFallback(env, "hello", { maxRetryRounds: 1 });
  assert.equal(result.provider, "cloudflare");
  assert.equal(result.text, "hello from Workers AI");
  assert.equal(result.usage.total_tokens, 5);
  assert.equal(modelSeen, "@cf/meta/llama-3.1-8b-instruct");
});


test("AI provider request timeout defaults to 60 seconds and is safely bounded", () => {
  assert.equal(requestTimeoutMs({}), 60000);
  assert.equal(requestTimeoutMs({ AI_REQUEST_TIMEOUT_MS: "45000" }), 45000);
  assert.equal(requestTimeoutMs({ AI_REQUEST_TIMEOUT_MS: "5" }), 1000);
  assert.equal(requestTimeoutMs({ AI_REQUEST_TIMEOUT_MS: "999999" }), 120000);
  assert.equal(requestTimeoutMs({ AI_REQUEST_TIMEOUT_MS: "invalid" }), 60000);
});

test("Groq TPM retry hint from the production alert is parsed precisely", () => {
  const hint = retryHintFromMessage("Please try again in 4.05s.");
  assert.equal(hint, "4.05s");
  const now = Date.parse("2026-12-11T00:00:00.000Z");
  assert.equal(cooldownFor(429, hint, now), "2026-12-11T00:00:04.050Z");
});


test("a short Gemini completion falls back without putting Gemini into cooldown", async () => {
  const { generateWithFallback } = await import("../src/ai.js");
  const health = new Map();
  const db = {
    prepare() {
      return { bind(...values) {
        return {
          async first() {
            const row = health.get(values[0]);
            return row ? { cooldown_until: row.cooldown_until, last_error: row.last_error } : null;
          },
          async run() {
            const [provider, cooldown_until, last_status, last_error, updated_at] = values;
            health.set(provider, { cooldown_until, last_status, last_error, updated_at });
            return {};
          }
        };
      }};
    }
  };
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url) => {
    calls.push(String(url));
    if (String(url).includes("generativelanguage.googleapis.com")) {
      return new Response(JSON.stringify({
        candidates: [{ content: { parts: [{ text: "tiny" }] } }],
        usageMetadata: { promptTokenCount: 2, candidatesTokenCount: 1, totalTokenCount: 3 }
      }), { status: 200, headers: { "content-type": "application/json" } });
    }
    return new Response(JSON.stringify({
      choices: [{ message: { content: "This is a sufficiently long response from the backup provider." } }],
      usage: { prompt_tokens: 4, completion_tokens: 10, total_tokens: 14 }
    }), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const result = await generateWithFallback(
      { DB: db, GOOGLE_API_KEY: "gemini-test", GROQ_API_KEY: "groq-test", AI_PROVIDER_ORDER: "gemini,groq" },
      "Write a detailed response",
      { minWords: 5, maxRetryRounds: 1 }
    );
    assert.equal(result.provider, "groq");
    assert.equal(calls.length, 2);
    assert.equal(health.get("gemini").cooldown_until, null);
    assert.match(health.get("gemini").last_error, /short response/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("legacy Gemini cooldown from a short response is ignored", async () => {
  const { generateWithFallback } = await import("../src/ai.js");
  const health = new Map([["gemini", {
    cooldown_until: new Date(Date.now() + 60000).toISOString(),
    last_error: "gemini returned a short response"
  }]]);
  const db = {
    prepare() {
      return { bind(...values) {
        return {
          async first() {
            const row = health.get(values[0]);
            return row ? { cooldown_until: row.cooldown_until, last_error: row.last_error } : null;
          },
          async run() {
            const [provider, cooldown_until, last_status, last_error, updated_at] = values;
            health.set(provider, { cooldown_until, last_status, last_error, updated_at });
            return {};
          }
        };
      }};
    }
  };
  const originalFetch = globalThis.fetch;
  let geminiCalls = 0;
  globalThis.fetch = async () => {
    geminiCalls += 1;
    return new Response(JSON.stringify({
      candidates: [{ content: { parts: [{ text: "A recovered Gemini response with enough useful words." }] } }],
      usageMetadata: { promptTokenCount: 2, candidatesTokenCount: 8, totalTokenCount: 10 }
    }), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const result = await generateWithFallback(
      { DB: db, GOOGLE_API_KEY: "gemini-test", AI_PROVIDER_ORDER: "gemini" },
      "Write a detailed response",
      { minWords: 5, maxRetryRounds: 1 }
    );
    assert.equal(result.provider, "gemini");
    assert.equal(geminiCalls, 1);
    assert.equal(health.get("gemini").cooldown_until, null);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
