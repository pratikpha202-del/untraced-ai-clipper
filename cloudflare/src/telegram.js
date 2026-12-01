import { buildScriptPrompt, createProjectManifest, parseStoryRequest, splitMessage } from "./logic.js";
const TELEGRAM_API = "https://api.telegram.org";
const GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models";
function allowedIds(env) {
  return new Set(String(env.TELEGRAM_ALLOWED_USER_IDS || "").split(",").map((v) => v.trim()).filter((v) => /^\d+$/.test(v)));
}
async function telegram(env, method, payload, timeoutMs = 45000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${TELEGRAM_API}/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify(payload || {}), signal: controller.signal
    });
    const body = await response.json();
    if (!response.ok || !body.ok) throw new Error(body.description || `Telegram API ${method} failed`);
    return body.result;
  } finally { clearTimeout(timer); }
}
async function sendText(env, chatId, text, replyMarkup) {
  const chunks = splitMessage(text);
  for (let index = 0; index < chunks.length; index += 1) {
    const payload = { chat_id: chatId, text: chunks[index] };
    if (replyMarkup && index === chunks.length - 1) payload.reply_markup = replyMarkup;
    await telegram(env, "sendMessage", payload);
  }
}
async function answerCallback(env, callbackId, text) {
  if (callbackId) await telegram(env, "answerCallbackQuery", { callback_query_id: callbackId, text: String(text).slice(0, 180) });
}
async function makeShortRef(projectId) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(projectId));
  return [...new Uint8Array(digest)].slice(0, 8).map((byte) => byte.toString(16).padStart(2, "0")).join("");
}
async function keyboard(env, projectId) {
  const ref = await makeShortRef(projectId);
  await env.PROJECTS.put(`ref:${ref}`, projectId);
  return { inline_keyboard: [[
    { text: "Approve script", callback_data: `approve:${ref}` },
    { text: "Regenerate", callback_data: `regen:${ref}` },
    { text: "Reject", callback_data: `reject:${ref}` }
  ]] };
}
async function generateScript(env, topic, language, minutes) {
  if (!env.GOOGLE_API_KEY) throw new Error("Gemini API key is not configured on the bot host.");
  const model = env.GEMINI_TEXT_MODEL || "gemini-3.8-flash";
  const url = new URL(`${GEMINI_API}/${encodeURIComponent(model)}:generateContent`);
  url.searchParams.set("key", env.GOOGLE_API_KEY);
  const response = await fetch(url, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({
      contents: [{ parts: [{ text: buildScriptPrompt(topic, language, minutes) }] }],
      generationConfig: { temperature: 0.65, maxOutputTokens: 12000 }
    })
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body?.error?.message || `Gemini API returned HTTP ${response.status}`);
  const script = (body?.candidates?.[0]?.content?.parts || []).map((part) => part.text || "").join("").trim();
  if (script.split(/\s+/).filter(Boolean).length < 500) throw new Error("Gemini returned a short script. Please try again.");
  return script;
}
async function saveProject(env, project) {
  await env.PROJECTS.put(`project:${project.project_id}`, JSON.stringify(project));
}
async function createOrUpdateScript(env, chatId, userId, requestText, existingProject = null) {
  const { topic, language, minutes } = parseStoryRequest(requestText);
  await sendText(env, chatId, `UNTRACED is writing your ${minutes}-minute ${language} script about:\n${topic}\n\nThis may take a little time.`);
  const project = existingProject || createProjectManifest(topic);
  const script = await generateScript(env, topic, language, minutes);
  project.script = {
    file: "scripts/narration.txt", language, target_minutes: minutes,
    word_count: script.split(/\s+/).filter(Boolean).length, status: "awaiting_approval", text: script
  };
  project.status = "script_awaiting_approval";
  await saveProject(env, project);
  await env.PROJECTS.put(`latest:${userId}`, project.project_id);
  await sendText(env, chatId,
    `UNTRACED SCRIPT READY\nTopic: ${topic}\nLanguage: ${language}\nTarget: ${minutes} minutes\nWords: ${project.script.word_count}\nProject: ${project.project_id}\n\n${script}`,
    await keyboard(env, project.project_id)
  );
}
async function handleMessage(env, update) {
  const message = update.message;
  const chat = message?.chat || {};
  const sender = message?.from || {};
  const chatId = Number(chat.id);
  const userId = String(sender.id || "");
  if (!chatId || !userId) return;
  if (!allowedIds(env).has(userId) || chat.type !== "private") {
    if (chat.type === "private") await sendText(env, chatId, "This UNTRACED bot is private and not authorized for this account.");
    return;
  }
  const text = String(message.text || "").trim();
  if (!text) return;
  const command = text.split(/\s+/, 1)[0].split("@", 1)[0].toLowerCase();
  if (command === "/start" || command === "/help") {
    await sendText(env, chatId,
      "UNTRACED AI STUDIO - TELEGRAM CONTROL\n\nSend a story/topic in normal language, or use:\n/story topic | English | 8\n/script topic | Marathi | 10\n/status - latest project status\n/help - commands\n\nThe bot writes a 7-10 minute script and sends it here with Approve, Regenerate and Reject buttons. Supported languages: English, Hindi, Marathi."
    );
    return;
  }
  if (command === "/status") {
    const projectId = await env.PROJECTS.get(`latest:${userId}`);
    if (!projectId) { await sendText(env, chatId, "No project found yet. Send a topic to begin."); return; }
    const project = await env.PROJECTS.get(`project:${projectId}`, "json");
    if (!project) { await sendText(env, chatId, "The saved project could not be found."); return; }
    await sendText(env, chatId, `Project: ${project.project_id}\nTopic: ${project.topic}\nStatus: ${project.status}`);
    return;
  }
  if (command === "/story" || command === "/script") { await createOrUpdateScript(env, chatId, userId, text); return; }
  if (text.startsWith("/")) { await sendText(env, chatId, "Unknown command. Send /help to see commands."); return; }
  await createOrUpdateScript(env, chatId, userId, `/story ${text}`);
}
async function handleCallback(env, callback) {
  const userId = String(callback?.from?.id || "");
  const callbackId = callback?.id;
  const chatId = Number(callback?.message?.chat?.id || userId);
  if (!allowedIds(env).has(userId)) { await answerCallback(env, callbackId, "You are not authorized to control this bot."); return; }
  const [action, ref] = String(callback?.data || "").split(":", 2);
  const projectId = ref ? await env.PROJECTS.get(`ref:${ref}`) : null;
  if (!projectId) { await answerCallback(env, callbackId, "Project reference not found. Send the story request again."); return; }
  const project = await env.PROJECTS.get(`project:${projectId}`, "json");
  if (!project) { await answerCallback(env, callbackId, "Saved project not found."); return; }
  if (action === "approve" || action === "reject") {
    const status = action === "approve" ? "approved" : "rejected";
    project.script = { ...project.script, status };
    project.status = `script_${status}`;
    await saveProject(env, project);
    const reply = action === "approve" ? "Script approved. It is saved and ready for the next production stage." : "Script rejected. Send /story with updated instructions for a new version.";
    await answerCallback(env, callbackId, reply);
    await sendText(env, chatId, `${reply}\nProject: ${projectId}`);
    return;
  }
  if (action === "regen") {
    await answerCallback(env, callbackId, "Regenerating script...");
    const language = project.script?.language || "English";
    const minutes = project.script?.target_minutes || 8;
    await createOrUpdateScript(env, chatId, userId, `/story ${project.topic} | ${language} | ${minutes}`, project);
    return;
  }
  await answerCallback(env, callbackId, "Unknown action.");
}
export async function processTelegramUpdate(env, update) {
  if (update?.callback_query) await handleCallback(env, update.callback_query);
  else if (update?.message) await handleMessage(env, update);
}
export async function sendTelegramText(env, chatId, text) { return sendText(env, chatId, text); }
