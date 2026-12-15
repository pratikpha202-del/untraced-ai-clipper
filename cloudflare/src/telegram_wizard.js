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
  if (s.step === "reels") {
    return {
      text: "UNTRACED CREATOR SETUP\nTopic: " + s.topic + "\nLanguage: " + s.language + "\nDuration: " + s.duration + " min\n\n3/3 — How many YouTube Shorts should be created separately from Instagram/Facebook Reels?",
      keyboard: { inline_keyboard: [[
        { text: selected("1 Reel", s.shorts_count, 1), callback_data: "wiz:shorts_count:1" },
        { text: selected("3 Reels", s.shorts_count, 3), callback_data: "wiz:shorts_count:3" },
        { text: selected("5 Reels", s.shorts_count, 5), callback_data: "wiz:shorts_count:5" }
      ]] }
    };
  }
  if (s.step === "confirm") {
    return {
      text: "UNTRACED CONTENT SUMMARY\nTopic: " + s.topic + "\nLanguage: " + s.language + "\nVideo duration: " + s.duration + " min\nShared YouTube Shorts: " + s.shorts_count + "\nPlatforms planned: YouTube, Instagram, Facebook\n\nConfirm to generate. Publishing approval will be requested separately after the finished video is ready.",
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
  await stateSet(env, userId, state);
  await render(env, chatId, state, view.text, view.keyboard);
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
  const state = { step: "topic", chat_id: Number(chatId), message_id: null };
  const message = await send(env, chatId,
    "Welcome to UNTRACED Creator Bot!\n\nSend your story/video topic.\nExample: The room that wasn't there\n\nI'll ask one question at a time.");
  state.message_id = message?.message_id || null;
  await stateSet(env, userId, state);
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
  const expectedStep = { language: "language", duration: "duration", shorts_count: "reels" };
  if (action === "confirm") {
    if (s.step !== "confirm" || value !== "yes") {
      await answerCallback(env, callback, "Complete each step first.");
      return true;
    }
    await answerCallback(env, callback, "Generating...");
    await render(env, chatId, s, "UNTRACED is generating your video script now.\nTopic: " + s.topic + "\nLanguage: " + s.language + "\nDuration: " + s.duration + " min\nReels/Shorts: " + s.shorts_count);
    await stateClear(env, userId);
    await generate(chatId, userId, "/story " + s.topic + " | " + s.language + " | " + s.duration, {
      shorts_count: s.shorts_count,
      duration: s.duration,
      language: s.language,
      publish_mode: "youtube_only"
    });
    return true;
  }
  const allowed = {
    language: { step: "language", values: ["Marathi", "Hindi", "English"], next: "duration" },
    duration: { step: "duration", values: ["2-3", "5-7", "7-15"], next: "reels" },
    shorts_count: { step: "reels", values: ["1", "3", "5"], next: "confirm" }
  };
  const rule = allowed[action];
  if (!rule || s.step !== rule.step || !rule.values.includes(value)) {
    await answerCallback(env, callback, "This step is already complete. Continue with the current step.");
    return true;
  }
  s[action] = action === "shorts_count" ? Number(value) : value;
  s.step = rule.next;
  await stateSet(env, userId, s);
  await answerCallback(env, callback, "Saved");
  await showStage(env, chatId, userId, s);
  return true;
}
