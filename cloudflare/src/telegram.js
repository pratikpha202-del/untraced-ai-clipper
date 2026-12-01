import { buildScriptPrompt, createProjectManifest, parseStoryRequest, splitMessage } from "./logic.js";
import { recordUsage, usageSummary } from "./usage.js";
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
  await env.DB.prepare("INSERT OR REPLACE INTO callback_refs (ref, project_id, created_at) VALUES (?, ?, ?)")
    .bind(ref, projectId, new Date().toISOString()).run();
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
    body: JSON.stringify({ contents: [{ parts: [{ text: buildScriptPrompt(topic, language, minutes) }] }],
      generationConfig: { temperature: 0.65, maxOutputTokens: Math.min(4600, Math.max(3000, minutes * 400)) } })
  });
  let body = {}; try { body = await response.json(); } catch {}
  const usage = body?.usageMetadata || {};
  const metrics = { model, prompt_tokens: Number(usage.promptTokenCount || 0), output_tokens: Number(usage.candidatesTokenCount || 0), total_tokens: Number(usage.totalTokenCount || 0) };
  if (!response.ok) { const error = new Error(body?.error?.message || `Gemini API returned HTTP ${response.status}`); error.httpStatus = response.status; error.usage = metrics; throw error; }
  const script = (body?.candidates?.[0]?.content?.parts || []).map((part) => part.text || "").join("").trim();
  if (script.split(/\\s+/).filter(Boolean).length < 500) { const error = new Error("Gemini returned a short script. Please try again."); error.usage = metrics; throw error; }
  return { script, usage: metrics };
}
async function getProject(env, projectId) {
  const row = await env.DB.prepare("SELECT project_json FROM projects WHERE project_id = ?").bind(projectId).first();
  return row?.project_json ? JSON.parse(row.project_json) : null;
}
async function saveProject(env, project) {
  const now = new Date().toISOString();
  project.updated_at = now;
  await env.DB.prepare(`INSERT INTO projects (project_id, user_id, topic, status, created_at, updated_at, project_json)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(project_id) DO UPDATE SET user_id=excluded.user_id, topic=excluded.topic,
      status=excluded.status, updated_at=excluded.updated_at, project_json=excluded.project_json`)
    .bind(project.project_id, String(project.owner_user_id), project.topic, project.status,
      project.created_at || now, now, JSON.stringify(project)).run();
}
async function setLatestProject(env, userId, projectId) {
  await env.DB.prepare(`INSERT INTO user_latest_projects (user_id, project_id, updated_at)
    VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET project_id=excluded.project_id, updated_at=excluded.updated_at`)
    .bind(String(userId), projectId, new Date().toISOString()).run();
}
async function getLatestProject(env, userId) {
  const row = await env.DB.prepare("SELECT project_id FROM user_latest_projects WHERE user_id = ?").bind(String(userId)).first();
  return row?.project_id || null;
}
async function createOrUpdateScript(env, chatId, userId, requestText, existingProject = null) {
  const { topic, language, minutes } = parseStoryRequest(requestText);
  await sendText(env, chatId, `UNTRACED is writing your ${minutes}-minute ${language} script about:\n${topic}\n\nThis may take a little time.`);
  const project = existingProject || createProjectManifest(topic);
  project.owner_user_id = String(userId);
  const requestId = crypto.randomUUID();
  let generated;
  try {
    generated = await generateScript(env, topic, language, minutes);
    await recordUsage(env, { request_id: requestId, user_id: userId, project_id: project.project_id, model: generated.usage.model, status: "success", ...generated.usage });
  } catch (error) {
    await recordUsage(env, { request_id: requestId, user_id: userId, project_id: project.project_id, model: error?.usage?.model || env.GEMINI_TEXT_MODEL || "gemini-3.8-flash", status: "failed", ...error?.usage, error_code: error?.httpStatus || "generation_error" });
    throw error;
  }
  const script = generated.script;
  project.script = {
    file: "scripts/narration.txt", language, target_minutes: minutes,
    word_count: script.split(/\s+/).filter(Boolean).length, status: "awaiting_approval",
    usage: generated.usage, generation_request_id: requestId
  };
  project.files = { ...(project.files || {}), "scripts/narration.txt": script };
  project.status = "script_awaiting_approval";
  await saveProject(env, project);
  await setLatestProject(env, userId, project.project_id);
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
      "UNTRACED AI STUDIO - TELEGRAM CONTROL\n\nSend a story/topic in normal language, or use:\n/story topic | English | 8\n/script topic | Marathi | 10\n/status - latest project status\n/usage - private admin usage report\n/help - commands\n\nThe bot writes a 7-10 minute script and sends it here with Approve, Regenerate and Reject buttons. Supported languages: English, Hindi, Marathi."
    );
    return;
  }
  if (command === "/usage" || command === "/admin") {
    const admins = new Set(String(env.TELEGRAM_ADMIN_USER_IDS || env.TELEGRAM_ALLOWED_USER_IDS || "").split(",").map((v) => v.trim()).filter((v) => /^\\d+$/.test(v)));
    if (!admins.has(userId)) { await sendText(env, chatId, "Admin access required."); return; }
    await sendText(env, chatId, await usageSummary(env));
    return;
  }
  if (command === "/status") {
    const projectId = await getLatestProject(env, userId);
    if (!projectId) { await sendText(env, chatId, "No project found yet. Send a topic to begin."); return; }
    const project = await getProject(env, projectId);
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
  const refRow = ref ? await env.DB.prepare("SELECT project_id FROM callback_refs WHERE ref = ?").bind(ref).first() : null;
  const projectId = refRow?.project_id || null;
  if (!projectId) { await answerCallback(env, callbackId, "Project reference not found. Send the story request again."); return; }
  const project = await getProject(env, projectId);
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
