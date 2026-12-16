const API = "https://api.telegram.org";
async function call(env, method, payload) {
  const r = await fetch(API + "/bot" + env.TELEGRAM_BOT_TOKEN + "/" + method, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(payload)
  });
  const data = await r.json();
  if (!r.ok || !data.ok) throw new Error(data.description || "Telegram API error");
  return data.result;
}
async function answerCallback(env, callback, text) {
  if (callback?.id) await call(env, "answerCallbackQuery", { callback_query_id: callback.id, text });
}
function toPlainText(value) {
  const lines = String(value ?? "").replace(/\r/g, "").split("\n");
  const output = [];
  const isSeparator = (line) => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].includes("|") && i + 1 < lines.length && isSeparator(lines[i + 1])) {
      const headers = cells(lines[i]);
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        const values = cells(lines[i]);
        const fields = headers.map((header, index) => header ? header + ": " + (values[index] || "—") : "").filter(Boolean);
        output.push(fields.length ? "• " + fields.join("\n  ") : "• " + values.join(" — "));
        i += 1;
      }
      i -= 1;
      continue;
    }
    output.push(lines[i]);
  }
  return output.join("\n").trim();
}
async function send(env, chatId, text, reply_markup) {
  return call(env, "sendMessage", { chat_id: chatId, text: toPlainText(text), ...(reply_markup ? { reply_markup } : {}) });
}
async function render(env, chatId, state, text, reply_markup) {
  if (state.message_id) {
    return call(env, "editMessageText", {
      chat_id: chatId, message_id: state.message_id, text: toPlainText(text),
      reply_markup: reply_markup || { inline_keyboard: [] }
    });
  }
  const message = await send(env, chatId, text, reply_markup);
  state.message_id = message?.message_id || null;
  return message;
}
async function stateGet(env, userId) {
  const row = await env.DB.prepare("SELECT state_json FROM telegram_wizard_states WHERE user_id = ?").bind(String(userId)).first();
  return row ? JSON.parse(row.state_json) : null;
}
export async function hasWizardState(env, userId) {
  return Boolean(await stateGet(env, userId));
}
async function stateSet(env, userId, state) {
  await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id, state_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at")
    .bind(String(userId), JSON.stringify(state), new Date().toISOString()).run();
}
async function stateClear(env, userId) {
  await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(String(userId)).run();
}
function selected(label, current, value) {
  return (current === value ? "✓ " : "") + label;
}
function stageView(s) {
  if (s.step === "language") {
    return {
      text: "UNTRACED CREATOR SETUP\nTopic: " + s.topic + "\n\n1/3 — Choose video language:",
      keyboard: { inline_keyboard: [[
        { text: selected("मराठी", s.language, "Marathi"), callback_data: "wiz:language:Marathi" },
        { text: selected("हिन्दी", s.language, "Hindi"), callback_data: "wiz:language:Hindi" },
        { text: selected("English", s.language, "English"), callback_data: "wiz:language:English" }
      ]] }
    };
  }
  if (s.step === "duration") {
    return {
      text: "UNTRACED CREATOR SETUP\nTopic: " + s.topic + "\nLanguage: " + s.language + "\n\n2/3 — Choose video duration:",
      keyboard: { inline_keyboard: [[
        { text: selected("2–3 min", s.duration, "2-3"), callback_data: "wiz:duration:2-3" },
        { text: selected("5–7 min", s.duration, "5-7"), callback_data: "wiz:duration:5-7" },
        { text: selected("7–15 min", s.duration, "7-15"), callback_data: "wiz:duration:7-15" }
      ]] }
    };
  }
  if (s.step === "confirm") {
    return {
      text: "UNTRACED STORY SETUP — 3/3\nTopic: " + s.topic + "\nLanguage: " + s.language + "\nYouTube long-video duration: " + s.duration + " min\n\n3/3 — Confirm your story settings to generate the script. Reels are created separately in Reels Studio.",
      keyboard: { inline_keyboard: [
        [{ text: "Confirm & Generate", callback_data: "wiz:confirm:yes" }],
        [{ text: "Change Topic", callback_data: "wiz:back:topic" }]
      ] }
    };
  }
  return { text: "Send your story/video topic to begin.", keyboard: null };
}
async function showStage(env, chatId, userId, state) {
  const view = stageView(state);
  // Each numbered question gets its own Telegram message. Editing the same
  // message can make the intermediate 2/3 duration step easy to miss on mobile.
  if (state.message_id) {
    try {
      await call(env, "editMessageReplyMarkup", {
        chat_id: chatId, message_id: state.message_id,
        reply_markup: { inline_keyboard: [] }
      });
    } catch {}
  }
  const message = await send(env, chatId, view.text, view.keyboard);
  state.message_id = message?.message_id || state.message_id || null;
  await stateSet(env, userId, state);
}
export async function beginStoryWizard(env, chatId, userId, topic) {
  const cleanTopic = String(topic || "").trim().slice(0, 300);
  if (cleanTopic.length < 3) {
    await send(env, chatId, "Please send /story followed by a topic (at least 3 characters).\nExample: /story पुण्यातील रहस्यमय वाडा");
    return false;
  }
  const state = { step: "language", topic: cleanTopic, chat_id: Number(chatId), message_id: null };
  const message = await send(env, chatId, "UNTRACED STORY SETUP\nTopic: " + cleanTopic + "\n\nChoose your story language:", {
    inline_keyboard: [[
      { text: "मराठी", callback_data: "wiz:language:Marathi" },
      { text: "हिन्दी", callback_data: "wiz:language:Hindi" },
      { text: "English", callback_data: "wiz:language:English" }
    ]]
  });
  state.message_id = message?.message_id || null;
  await stateSet(env, userId, state);
  return true;
}
export async function beginWizard(env, chatId, userId) {
  await stateClear(env, userId);
  const state = { step: "studio_menu", chat_id: Number(chatId), message_id: null };
  const keyboard = { inline_keyboard: [
    [{ text: "📖 Story Studio — YouTube Long", callback_data: "studio:story" }],
    [{ text: "🎞️ Reels Studio", callback_data: "studio:reels" }],
    [{ text: "📰 News Studio", callback_data: "studio:news" }],
    [{ text: "🔎 Deep Research Studio", callback_data: "studio:deep" }],
    [{ text: "🧰 Asset Studio", callback_data: "studio:assets" }]
  ] };
  const message = await send(env, chatId, "🎬 UNTRACED AI STUDIO\n\nकुठलं काम सुरू करायचं आहे? खालील Studio निवड:", keyboard);
  state.message_id = message?.message_id || null;
  await stateSet(env, userId, state);
}
export async function handleStudioMenuCallback(env, callback) {
  const data = String(callback?.data || "");
  if (!data.startsWith("studio:")) return false;
  const chatId = Number(callback.message?.chat?.id || callback.from?.id || 0);
  const userId = String(callback.from?.id || "");
  const action = data.split(":")[1] || "";
  const current = await stateGet(env, userId);
  if (action === "menu") { await answerCallback(env, callback, "Main menu"); await beginWizard(env, chatId, userId); return true; }
  if (!current || current.step !== "studio_menu") { await answerCallback(env, callback, "Menu expired. Send /start."); return true; }
  if (action === "story") {
    const state = { step: "topic", studio: "story", chat_id: chatId, message_id: current.message_id || null };
    await stateSet(env, userId, state); await answerCallback(env, callback, "Story Studio selected");
    await render(env, chatId, state, "📖 STORY STUDIO — YouTube Long\n\nकोणत्या विषयावर Story बनवायची? Topic पाठव."); return true;
  }
  if (action === "reels") {
    await stateClear(env, userId);
    await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id, state_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at")
      .bind("reel-swapper:setup:" + userId, JSON.stringify({ kind: "reels", step: "awaiting_video", chat_id: chatId }), new Date().toISOString()).run();
    await answerCallback(env, callback, "Reels Studio selected");
    await render(env, chatId, current, "🎞️ REELS STUDIO\nकशी Reel बनवायची?", { inline_keyboard: [
      [{ text: "Topic → Reel", callback_data: "reelmode:topic" }],
      [{ text: "Script → Reel", callback_data: "reelmode:script" }],
      [{ text: "Instagram Link / Video → Reel", callback_data: "reelmode:source" }],
      [{ text: "⬅️ Main Menu", callback_data: "studio:menu" }]
    ] }); return true;
  }
  if (action === "news" || action === "deep") {
    await stateClear(env, userId); await answerCallback(env, callback, action + " selected");
    const command = action === "news" ? "/news" : "/deep";
    await render(env, chatId, current, (action === "news" ? "📰 NEWS STUDIO" : "🔎 DEEP RESEARCH STUDIO") + "\n\nविषय किंवा source link देण्यासाठी हा format वापर:\n" + command + " विषय | optional source notes\n\nउदा. " + command + " जगातील रहस्यमय ठिकाणे"); return true;
  }
  if (action === "assets") {
    await answerCallback(env, callback, "Asset Studio selected");
    await render(env, chatId, current, "🧰 ASSET STUDIO\nसध्या उपलब्ध actions:", { inline_keyboard: [
      [{ text: "CHAR_PRATIK फोटो सेट करा", callback_data: "studio:character" }],
      [{ text: "Rig Parts Inventory", callback_data: "studio:rigparts" }],
      [{ text: "⬅️ Main Menu", callback_data: "studio:menu" }]
    ] }); return true;
  }
  if (action === "character" || action === "rigparts") {
    await answerCallback(env, callback, action === "character" ? "Character setup" : "Rig inventory");
    await render(env, chatId, current, action === "character" ? "CHAR_PRATIK साठी /setcharacter पाठव आणि मागितल्यावर फोटो पाठव." : "/rigparts पाठवून सध्याचे rig parts तपास."); return true;
  }
  await answerCallback(env, callback, "Unknown Studio"); return true;
}
export async function cancelWizard(env, chatId, userId) {
  const state = await stateGet(env, userId);
  await stateClear(env, userId);
  if (state?.message_id) await render(env, chatId, state, "Setup cancelled. Send /start whenever you want to begin.");
  else await send(env, chatId, "Setup cancelled. Send /start whenever you want to begin.");
}
export async function backWizard(env, chatId, userId) {
  const state = await stateGet(env, userId) || { chat_id: Number(chatId), message_id: null };
  state.step = "topic";
  delete state.topic;
  delete state.language;
  delete state.duration;
  delete state.shorts_count;
  const message = await render(env, chatId, state, "Send your story/video topic. I'll keep the setup in this same message.");
  if (!state.message_id && message?.message_id) state.message_id = message.message_id;
  await stateSet(env, userId, state);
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
    const state = { step: "language", topic: text.slice(0, 300), chat_id: Number(chatId), message_id: null };
    await showStage(env, chatId, userId, state);
    return true;
  }
  if (s.step === "topic") {
    if (text.length < 3 || /^\d+$/.test(text)) {
      await render(env, chatId, s, "Please send a topic with at least 3 characters.");
      await stateSet(env, userId, s);
      return true;
    }
    s.topic = text.slice(0, 300);
    s.step = "language";
    await showStage(env, chatId, userId, s);
    return true;
  }
  await send(env, chatId, "Please use the buttons in the current setup step. Send /back to change topic or /cancel to stop.");
  return true;
}
export async function handleWizardCallback(env, callback, generate) {
  const data = String(callback.data || "");
  if (!data.startsWith("wiz:")) return false;
  const chatId = callback.message?.chat?.id || callback.from.id;
  const userId = String(callback.from.id);
  const [, action, value] = data.split(":");
  const s = await stateGet(env, userId);
  if (!s) {
    await answerCallback(env, callback, "Setup expired. Send /start.");
    return true;
  }
  if (action === "cancel") {
    await stateClear(env, userId);
    await answerCallback(env, callback, "Cancelled");
    await render(env, chatId, s, "Setup cancelled. Send /start to begin.");
    return true;
  }
  if (action === "back" && value === "topic") {
    s.step = "topic";
    delete s.topic; delete s.language; delete s.duration; delete s.shorts_count;
    await stateSet(env, userId, s);
    await answerCallback(env, callback, "Change topic");
    await render(env, chatId, s, "Send your story/video topic.");
    return true;
  }
  const expectedStep = { language: "language", duration: "duration" };
  if (action === "confirm") {
    if (s.step !== "confirm" || value !== "yes") {
      await answerCallback(env, callback, "Complete each step first.");
      return true;
    }
    await answerCallback(env, callback, "Generating...");
    await render(env, chatId, s, "UNTRACED Story Studio is generating your YouTube long-video script.\nTopic: " + s.topic + "\nLanguage: " + s.language + "\nDuration: " + s.duration + " min\nReels are handled separately in Reels Studio.");
    await stateClear(env, userId);
    await generate(chatId, userId, "/story " + s.topic + " | " + s.language + " | " + s.duration, {
      duration: s.duration,
      language: s.language,
      publish_mode: "youtube_long_only"
    });
    return true;
  }
  const allowed = {
    language: { step: "language", values: ["Marathi", "Hindi", "English"], next: "duration" },
    duration: { step: "duration", values: ["2-3", "5-7", "7-15"], next: "confirm" }
  };
  const rule = allowed[action];
  if (!rule || s.step !== rule.step || !rule.values.includes(value)) {
    await answerCallback(env, callback, "This step is already complete. Continue with the current step.");
    return true;
  }
  s[action] = value;
  s.step = rule.next;
  await stateSet(env, userId, s);
  await answerCallback(env, callback, "Saved");
  await showStage(env, chatId, userId, s);
  return true;
}
