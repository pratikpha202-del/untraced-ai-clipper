const API = "https://api.telegram.org";
async function call(env, method, payload) {
  const r = await fetch(API + "/bot" + env.TELEGRAM_BOT_TOKEN + "/" + method, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(payload)
  });
  const data = await r.json();
  if (!r.ok || !data.ok) throw new Error(data.description || "Telegram API error");
  return data.result;
}
async function send(env, chatId, text, reply_markup) {
  await call(env, "sendMessage", { chat_id: chatId, text, ...(reply_markup ? { reply_markup } : {}) });
}
async function stateGet(env, userId) {
  const row = await env.DB.prepare("SELECT state_json FROM telegram_wizard_states WHERE user_id = ?").bind(String(userId)).first();
  return row ? JSON.parse(row.state_json) : null;
}
async function stateSet(env, userId, state) {
  await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id, state_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at")
    .bind(String(userId), JSON.stringify(state), new Date().toISOString()).run();
}
async function stateClear(env, userId) {
  await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(String(userId)).run();
}
function keyboard(s) {
  const mark = (k, v) => s[k] === v ? "✓ " : "";
  return { inline_keyboard: [
    [{text:mark("language","Marathi")+"मराठी",callback_data:"wiz:language:Marathi"},{text:mark("language","Hindi")+"हिन्दी",callback_data:"wiz:language:Hindi"},{text:mark("language","English")+"English",callback_data:"wiz:language:English"}],
    [{text:mark("duration","2-3")+"2-3 min",callback_data:"wiz:duration:2-3"},{text:mark("duration","5-7")+"5-7 min",callback_data:"wiz:duration:5-7"},{text:mark("duration","7-15")+"7-15 min",callback_data:"wiz:duration:7-15"}],
    [{text:mark("shorts_count",1)+"1",callback_data:"wiz:shorts_count:1"},{text:mark("shorts_count",3)+"3",callback_data:"wiz:shorts_count:3"},{text:mark("shorts_count",5)+"5",callback_data:"wiz:shorts_count:5"}],
    [{text:mark("publish_mode","all_platforms")+"Publish on ALL platforms ✓",callback_data:"wiz:publish_mode:all_platforms"}],
    [{text:"Confirm & Generate",callback_data:"wiz:confirm:yes"}],
    [{text:"Change topic",callback_data:"wiz:back:topic"},{text:"Cancel",callback_data:"wiz:cancel:yes"}]
  ]};
}
async function options(env, chatId, s) {
  const summary = "UNTRACED CONTENT SETUP\\nTopic: " + s.topic +
    "\\nLanguage: " + s.language + "\\nYouTube long video: " + s.duration + " min" +
    "\\nShared vertical clips: " + s.shorts_count + " for YouTube Shorts + Instagram Reels + Facebook Reels" +
    "\\nPublishing plan: ALL platforms (YouTube, Instagram, Facebook)" +
    "\\n\\nTap buttons to change. No separate Facebook teaser count. UNTRACED branding and platform-specific CTA rules are included.";
  await send(env, chatId, summary, keyboard(s));
}
export async function beginWizard(env, chatId, userId) {
  await stateSet(env, userId, { step: "topic" });
  await send(env, chatId, "Welcome to UNTRACED Creator Bot!\n\nSend your story/video topic. Example: The room that wasn't there\n\nThen choose language, long-video duration (2-3 / 5-7 / 7-15 min), shared vertical clip count, and ALL-platform publishing with buttons.\nSend /cancel to stop.");
}
export async function cancelWizard(env, chatId, userId) {
  await stateClear(env, userId);
  await send(env, chatId, "Setup cancelled. Send /start whenever you want to begin.");
}
export async function backWizard(env, chatId, userId) {
  await stateSet(env, userId, { step: "topic" });
  await send(env, chatId, "Send your topic again.");
}
export async function handleWizardText(env, chatId, userId, text) {
  const s = await stateGet(env, userId);
  if (/^\d+$/.test(text) && !s) {
    await send(env, chatId, "A number is not a command. Send /start and use the option buttons.");
    return true;
  }
  if (!s) {
    if (text.length < 3) {
      await send(env, chatId, "Please send a topic with at least 3 characters, or send /start.");
      return true;
    }
    const first = { step:"options", topic:text.slice(0,300), language:"Marathi", duration:"5-7", shorts_count:3, publish_mode:"all_platforms" };
    await stateSet(env, userId, first);
    await options(env, chatId, first);
    return true;
  }
  if (s.step === "topic") {
    if (text.length < 3 || /^\d+$/.test(text)) {
      await send(env, chatId, "Please send a topic with at least 3 characters.");
      return true;
    }
    const next = { step:"options", topic:text.slice(0,300), language:"Marathi", duration:"5-7", shorts_count:3, publish_mode:"all_platforms" };
    await stateSet(env, userId, next);
    await options(env, chatId, next);
    return true;
  }
  await send(env, chatId, "Please tap the option buttons. Send /back to change topic or /cancel to stop.");
  return true;
}
export async function handleWizardCallback(env, callback, generate) {
  const data = String(callback.data || "");
  if (!data.startsWith("wiz:")) return false;
  const chatId = callback.message?.chat?.id || callback.from.id;
  const userId = String(callback.from.id);
  const [, action, value] = data.split(":");
  const s = await stateGet(env, userId);
  if (action === "cancel") {
    await stateClear(env, userId);
    await call(env, "answerCallbackQuery", { callback_query_id:callback.id, text:"Cancelled" });
    await send(env, chatId, "Setup cancelled. Send /start to begin again.");
    return true;
  }
  if (action === "back") {
    await stateSet(env, userId, { step:"topic" });
    await call(env, "answerCallbackQuery", { callback_query_id:callback.id, text:"Send a new topic" });
    await send(env, chatId, "Send your topic again.");
    return true;
  }
  if (!s || s.step !== "options") {
    await call(env, "answerCallbackQuery", { callback_query_id:callback.id, text:"Setup expired. Send /start." });
    return true;
  }
  if (action === "confirm") {
    await call(env, "answerCallbackQuery", { callback_query_id:callback.id, text:"Generating script..." });
    await stateClear(env, userId);
    await generate(chatId, userId, "/story " + s.topic + " | " + s.language + " | " + s.duration, s);
    return true;
  }
  const allowed = { language:["Marathi","Hindi","English"], duration:["2-3","5-7","7-15"], shorts_count:["1","3","5"], publish_mode:["all_platforms"] };
  if (!allowed[action] || !allowed[action].includes(value)) {
    await call(env, "answerCallbackQuery", { callback_query_id:callback.id, text:"Invalid option" });
    return true;
  }
  s[action] = action === "shorts_count" ? Number(value) : value;
  await stateSet(env, userId, s);
  await call(env, "answerCallbackQuery", { callback_query_id:callback.id, text:"Saved" });
  await options(env, chatId, s);
  return true;
}
