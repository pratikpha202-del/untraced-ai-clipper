import test from "node:test";
import assert from "node:assert/strict";
import { providerOrder, isProviderConfigured } from "../src/ai.js";

test("providerOrder appends connected free fallbacks omitted from explicit order", () => {
  const env = {
    AI_PROVIDER_ORDER: "gemini,groq",
    OPENROUTER_API_KEY: "test-openrouter",
    SAMBANOVA_API_KEY: "test-sambanova",
    AI: { run: async () => ({ response: "ok" }) }
  };
  assert.deepEqual(providerOrder(env), ["gemini", "groq", "openrouter", "sambanova", "cloudflare"]);
});

test("providerOrder does not advertise unconfigured fallback providers", () => {
  const env = { AI_PROVIDER_ORDER: "gemini,groq" };
  assert.deepEqual(providerOrder(env), ["gemini", "groq"]);
});

test("provider configuration checks require actual credentials or AI binding", () => {
  assert.equal(isProviderConfigured({}, "openrouter"), false);
  assert.equal(isProviderConfigured({ OPENROUTER_API_KEY: "key" }, "openrouter"), true);
  assert.equal(isProviderConfigured({ AI: { run() {} } }, "cloudflare"), true);
});
