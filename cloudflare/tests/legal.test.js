import test from "node:test";
import assert from "node:assert/strict";
import { handleLegalPage } from "../src/legal.js";

test("serves all required public legal pages", async () => {
  for (const path of ["/privacy-policy", "/terms", "/data-deletion"]) {
    const response = handleLegalPage(new Request("https://example.test" + path));
    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type"), /text\/html/);
    const html = await response.text();
    assert.match(html, /UNTRACED AI STUDIO/);
    assert.match(html, /Pratikpha202@gmail\.com/);
  }
});

test("returns null for unrelated routes", () => {
  assert.equal(handleLegalPage(new Request("https://example.test/health")), null);
});

test("returns null for POST requests to unrelated routes so webhook handling can continue", () => {
  assert.equal(handleLegalPage(new Request("https://example.test/webhook", { method: "POST" })), null);
});

test("rejects unsupported methods for legal routes", () => {
  const response = handleLegalPage(new Request("https://example.test/terms", { method: "POST" }));
  assert.equal(response.status, 405);
});
