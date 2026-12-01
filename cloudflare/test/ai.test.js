import test from "node:test";
import assert from "node:assert/strict";
import { cooldownFor, parseRetryDelay, providerOrder, retryHintFromMessage } from "../src/ai.js";

test("provider order defaults to Gemini then Groq and removes duplicates", () => {
  assert.deepEqual(providerOrder({}), ["gemini", "groq"]);
  assert.deepEqual(providerOrder({ AI_PROVIDER_ORDER: "groq,gemini,groq,unknown" }), ["groq", "gemini"]);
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
  assert.equal(cooldownFor(401, null, now), "2026-12-01T06:00:00.000Z");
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
