import test from "node:test";
import assert from "node:assert/strict";
import { beginWizard, hasWizardState, handleWizardText, handleWizardCallback, handleStudioMenuCallback } from "../src/telegram_wizard.js";

function mockEnv() {
  const rows = new Map();
  const calls = [];
  let nextMessageId = 100;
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
  globalThis.fetch = async (url, options) => {
    const body = JSON.parse(options.body);
    const method = url.split("/").pop();
    calls.push({ method, body });
    return { ok:true, async json() { return { ok:true, result: method === "sendMessage" ? { message_id: nextMessageId++ } : { message_id: body.message_id || 100 } }; } };
  };
  return { env, rows, calls, restore() { globalThis.fetch = originalFetch; } };
}
async function choose(m, action, value, userId = 456) {
  return handleWizardCallback(m.env, {
    id: "cb-" + action + "-" + value,
    from: { id: userId },
    message: { message_id: 100, chat: { id: 123 } },
    data: "wiz:" + action + ":" + value
  }, async () => {});
}
async function chooseStudio(m, action, userId = 456) {
  return handleStudioMenuCallback(m.env, {
    id: "studio-" + action, from: { id: userId },
    message: { message_id: 100, chat: { id: 123 } },
    data: "studio:" + action
  });
}
async function startStory(m) {
  await beginWizard(m.env, 123, 456);
  await chooseStudio(m, "story");
}
test("wizard state is detectable so /start topic replies stay inside setup", async () => {
  const m = mockEnv();
  try {
    assert.equal(await hasWizardState(m.env, 456), false);
    await startStory(m);
    assert.equal(await hasWizardState(m.env, 456), true);
    await handleWizardText(m.env, 123, 456, "Haunted railway station");
    const state = JSON.parse(m.rows.get("456"));
    assert.equal(state.step, "language");
  } finally { m.restore(); }
});
test("start asks for topic and stores the single wizard message id", async () => {
  const m = mockEnv();
  try {
    await beginWizard(m.env, 123, 456);
    const state = JSON.parse(m.rows.get("456"));
    assert.equal(state.step, "studio_menu");
    assert.equal(state.message_id, 100);
    const sent = m.calls.find(x => x.method === "sendMessage");
    assert.match(sent.body.text, /UNTRACED AI STUDIO/);
    assert.deepEqual(sent.body.reply_markup.inline_keyboard.flat().map(x => x.callback_data),
      ["studio:story", "studio:reels", "studio:news", "studio:deep", "studio:assets"]);
    assert.equal(m.calls.filter(x => x.method === "sendMessage").length, 1);
  } finally { m.restore(); }
});
test("topic displays language choices as a separate numbered stage message", async () => {
  const m = mockEnv();
  try {
    await startStory(m);
    await handleWizardText(m.env, 123, 456, "Haunted railway station");
    const state = JSON.parse(m.rows.get("456"));
    assert.equal(state.step, "language");
    const sent = m.calls.filter(x => x.method === "sendMessage").at(-1);
    assert.match(sent.body.text, /Choose video language/);
    const buttons = sent.body.reply_markup.inline_keyboard.flat();
    assert.deepEqual(buttons.map(x => x.callback_data), ["wiz:language:Marathi", "wiz:language:Hindi", "wiz:language:English"]);
    assert.equal(m.calls.filter(x => x.method === "sendMessage").length, 2);
    assert.ok(m.calls.some(x => x.method === "editMessageReplyMarkup"));
  } finally { m.restore(); }
});
test("Story wizard shows the 2/3 duration step before 3/3 confirmation; Reels are separate", async () => {
  const m = mockEnv();
  try {
    await startStory(m);
    await handleWizardText(m.env, 123, 456, "The silent corridor");
    await choose(m, "language", "Marathi");
    let state = JSON.parse(m.rows.get("456"));
    assert.equal(state.step, "duration");
    let last = m.calls.filter(x => x.method === "sendMessage").at(-1);
    assert.match(last.body.text, /2\/3 — Choose video duration/);
    assert.deepEqual(last.body.reply_markup.inline_keyboard.flat().map(x => x.callback_data),
      ["wiz:duration:2-3", "wiz:duration:5-7", "wiz:duration:7-15"]);
    await choose(m, "duration", "5-7");
    state = JSON.parse(m.rows.get("456"));
    assert.equal(state.step, "confirm");
    last = m.calls.filter(x => x.method === "sendMessage").at(-1);
    assert.match(last.body.text, /3\/3 — Confirm your story settings/);
    assert.match(last.body.text, /Reels are created separately in Reels Studio/);
    assert.deepEqual(last.body.reply_markup.inline_keyboard.flat().map(x => x.callback_data),
      ["wiz:confirm:yes", "wiz:back:topic"]);
    assert.equal(m.calls.filter(x => x.method === "sendMessage").length, 4);
  } finally { m.restore(); }
});
test("repeated tap from an earlier step does not create another wizard response", async () => {
  const m = mockEnv();
  try {
    await startStory(m);
    await handleWizardText(m.env, 123, 456, "Haunted station");
    await choose(m, "language", "English");
    const sendsBefore = m.calls.filter(x => x.method === "sendMessage").length;
    await choose(m, "language", "English");
    assert.equal(m.calls.filter(x => x.method === "sendMessage").length, sendsBefore);
    assert.equal(m.calls.filter(x => x.method === "sendMessage").length, 3);
  } finally { m.restore(); }
});
test("Reels menu routes Topic, Script and Source Video buttons to existing Reel setup", async () => {
  const m = mockEnv();
  try {
    await beginWizard(m.env, 123, 456);
    await chooseStudio(m, "reels");
    const menu = m.calls.filter(x => x.method === "editMessageText").at(-1);
    assert.deepEqual(menu.body.reply_markup.inline_keyboard.flat().map(x => x.callback_data),
      ["reelmode:topic", "reelmode:script", "reelmode:source", "studio:menu"]);
    assert.equal(m.rows.has("456"), false);
    assert.equal(m.rows.has("reel-swapper:setup:456"), true);
  } finally { m.restore(); }
});
test("numeric text without an active wizard is not interpreted as a bot command", async () => {
  const m = mockEnv();
  try {
    const handled = await handleWizardText(m.env, 123, 456, "2");
    assert.equal(handled, true);
    assert.match(m.calls[0].body.text, /not a command/i);
  } finally { m.restore(); }
});
test("Story confirmation sends only long-form settings and never requests a Reels count", async () => {
  const m = mockEnv();
  let generated;
  try {
    await startStory(m);
    await handleWizardText(m.env, 123, 456, "Haunted station");
    await choose(m, "language", "Hindi");
    await choose(m, "duration", "7-15");
    await handleWizardCallback(m.env, {
      id: "cb-confirm", from: { id: 456 },
      message: { message_id: 100, chat: { id: 123 } }, data: "wiz:confirm:yes"
    }, async (...args) => { generated = args; });
    assert.match(generated[2], /^\/story Haunted station \| Hindi \| 7-15$/);
    assert.equal(generated[3].duration, "7-15");
    assert.equal(generated[3].language, "Hindi");
    assert.equal(generated[3].publish_mode, "youtube_long_only");
    assert.equal(Object.hasOwn(generated[3], "shorts_count"), false);
    assert.equal(m.rows.has("456"), false);
  } finally { m.restore(); }
});

test("story command topic starts by asking language instead of auto-generating", async () => {
  const m = mockEnv();
  try {
    const { beginStoryWizard } = await import("../src/telegram_wizard.js");
    await beginStoryWizard(m.env, 123, 456, "Punyatil rahasyamay wada");
    const state = JSON.parse(m.rows.get("456"));
    assert.equal(state.step, "language");
    assert.equal(state.topic, "Punyatil rahasyamay wada");
    const sent = m.calls.find(x => x.method === "sendMessage");
    assert.match(sent.body.text, /Choose your story language/);
    assert.deepEqual(sent.body.reply_markup.inline_keyboard.flat().map(x => x.callback_data),
      ["wiz:language:Marathi", "wiz:language:Hindi", "wiz:language:English"]);
  } finally { m.restore(); }
});
test("story command without topic asks for a topic and does not start generation", async () => {
  const m = mockEnv();
  try {
    const { beginStoryWizard } = await import("../src/telegram_wizard.js");
    const result = await beginStoryWizard(m.env, 123, 456, "");
    assert.equal(result, false);
    assert.equal(m.rows.has("456"), false);
    assert.match(m.calls[0].body.text, /followed by a topic/i);
  } finally { m.restore(); }
});
