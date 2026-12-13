import test from "node:test";
import assert from "node:assert/strict";
import { getOrCreateFlowBrowserSession } from "../src/flow_browser_session.js";

function mockEnv(savedSession = null, activeSession = true) {
  const state = { savedSession, acquired: 0, limits: 0, deleted: 0, inserted: 0 };
  const DB = { prepare(sql) { return { bind(...args) { return {
    async first() { return sql.startsWith("SELECT") ? (state.savedSession ? { session_id: state.savedSession } : null) : null; },
    async run() {
      if (sql.startsWith("DELETE")) { state.deleted += 1; state.savedSession = null; }
      if (sql.startsWith("INSERT")) { state.inserted += 1; state.savedSession = args[1]; }
      return { success: true };
    }
  }; } }; } };
  const BROWSER = {
    async getSession() { return activeSession ? { sessionId: savedSession } : null; },
    async limits() { state.limits += 1; return { available: true }; },
    async acquire() { state.acquired += 1; return { sessionId: "new-session" }; }
  };
  return { env: { DB, BROWSER }, state };
}

test("reuses an active session without acquiring another browser", async () => {
  const { env, state } = mockEnv("existing-session", true);
  const result = await getOrCreateFlowBrowserSession(env, "123");
  assert.deepEqual(result, { sessionId: "existing-session", reused: true });
  assert.equal(state.acquired, 0);
  assert.equal(state.deleted, 0);
});

test("replaces an expired session and persists the new session ID", async () => {
  const { env, state } = mockEnv("expired-session", false);
  const result = await getOrCreateFlowBrowserSession(env, "123");
  assert.deepEqual(result, { sessionId: "new-session", reused: false });
  assert.equal(state.deleted, 1);
  assert.equal(state.acquired, 1);
  assert.equal(state.inserted, 1);
});

test("does not create a session for an empty user ID", async () => {
  const { env, state } = mockEnv();
  await assert.rejects(() => getOrCreateFlowBrowserSession(env, ""), /Telegram user ID/);
  assert.equal(state.acquired, 0);
});

test("surfaces Browser Run 429 without an automatic second acquisition", async () => {
  const { env, state } = mockEnv();
  env.BROWSER.acquire = async () => { state.acquired += 1; throw new Error("429 Rate limit exceeded"); };
  await assert.rejects(() => getOrCreateFlowBrowserSession(env, "123"), /429/);
  assert.equal(state.acquired, 1);
});

test("does not acquire a second browser when checking a saved session is rate-limited", async () => {
  const { env, state } = mockEnv("existing-session", true);
  env.BROWSER.getSession = async () => { throw new Error("429 Rate limit exceeded"); };
  await assert.rejects(() => getOrCreateFlowBrowserSession(env, "123"), /429/);
  assert.equal(state.acquired, 0);
  assert.equal(state.deleted, 0);
});

test("closes a newly acquired session if its ID cannot be persisted", async () => {
  const { env, state } = mockEnv();
  let closed = null;
  env.DB.prepare = () => ({ bind() { return { async first() { return null; }, async run() { throw new Error("D1 write failed"); } }; } });
  env.BROWSER.closeSession = async (id) => { closed = id; };
  await assert.rejects(() => getOrCreateFlowBrowserSession(env, "123"), /D1 write failed/);
  assert.equal(closed, "new-session");
});
