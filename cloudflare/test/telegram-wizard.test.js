import test from "node:test";
import assert from "node:assert/strict";
import { beginWizard, handleWizardText, handleWizardCallback } from "../src/telegram_wizard.js";

function mockEnv() {
  const rows = new Map();
  const sent = [];
  const env = { TELEGRAM_BOT_TOKEN: "test", DB: { prepare(sql) {
    return { bind(...args) { return {
      async first() { return rows.has(String(args[0])) ? { state_json: rows.get(String(args[0])) } : null; },
      async run() {
        if (sql.startsWith("INSERT")) rows.set(String(args[0]), args[1]);
        if (sql.startsWith("DELETE")) rows.delete(String(args[0]));
        return {};
      }
    }; } };
  } } };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (_url, options) => {
    sent.push(JSON.parse(options.body));
    return { ok:true, async json() { return { ok:true, result:{} }; } };
  };
  return { env, rows, sent, restore() { globalThis.fetch = originalFetch; } };
}
test("start asks for a topic and stores a persistent wizard step", async () => {
  const m = mockEnv();
  try {
    await beginWizard(m.env, 123, 456);
    assert.equal(JSON.parse(m.rows.get("456")).step, "topic");
    assert.match(m.sent[0].text, /send your story\/video topic/i);
  } finally { m.restore(); }
});
test("topic creates selectable platform options with Shorts and Reels sharing one count", async () => {
  const m = mockEnv();
  try {
    await beginWizard(m.env, 123, 456);
    await handleWizardText(m.env, 123, 456, "Haunted railway station");
    const state = JSON.parse(m.rows.get("456"));
    assert.equal(state.step, "options");
    assert.equal(state.shorts_count, 3);
    assert.equal(state.duration, "5-7");
    assert.equal(state.publish_mode, "all_platforms");
    assert.match(m.sent[1].text, /Shared vertical clips: 3 for YouTube Shorts \+ Instagram Reels \+ Facebook Reels/);
    assert.ok(m.sent[1].reply_markup.inline_keyboard.flat().some(x => x.callback_data === "wiz:confirm:yes"));
  } finally { m.restore(); }
});
test("numeric text is not interpreted as a bot command without an active wizard", async () => {
  const m = mockEnv();
  try {
    assert.equal(await handleWizardText(m.env, 123, 456, "2"), true);
    assert.match(m.sent[0].text, /not a command/i);
  } finally { m.restore(); }
});
test("confirm passes saved distribution plan to script generation callback", async () => {
  const m = mockEnv();
  let generated;
  try {
    await beginWizard(m.env, 123, 456);
    await handleWizardText(m.env, 123, 456, "Haunted station");
    await handleWizardCallback(m.env, { id:"cb1", from:{id:456}, message:{chat:{id:123}}, data:"wiz:confirm:yes" },
      async (...args) => { generated = args; });
    assert.equal(generated[3].shorts_count, 3);
    assert.equal(generated[3].duration, "5-7");
    assert.equal(generated[3].publish_mode, "all_platforms");
    assert.equal(m.rows.has("456"), false);
  } finally { m.restore(); }
});

test("wizard offers the three duration ranges and all-platform publishing, without a Facebook teaser selector", async () => {
  const m = mockEnv();
  try {
    await beginWizard(m.env, 123, 456);
    await handleWizardText(m.env, 123, 456, "The silent corridor");
    const buttons = m.sent[1].reply_markup.inline_keyboard.flat();
    for (const value of ["2-3","5-7","7-15"]) assert.ok(buttons.some((x) => x.callback_data === "wiz:duration:" + value));
    assert.ok(buttons.some((x) => x.callback_data === "wiz:publish_mode:all_platforms"));
    assert.ok(!buttons.some((x) => x.callback_data.includes("facebook_teasers")));
  } finally { m.restore(); }
});
