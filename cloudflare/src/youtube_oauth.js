import { setSocialVerification } from "./access.js";

const GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth";
const GOOGLE_TOKEN = "https://oauth2.googleapis.com/token";
const YOUTUBE_SUBSCRIPTIONS = "https://www.googleapis.com/youtube/v3/subscriptions";
const YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube.readonly";

function base64url(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}
async function sha256(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}
async function notifyTelegram(env, chatId, message) {
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: chatId, text: String(message).slice(0, 4000) })
  });
  const payload = await response.json();
  if (!response.ok || !payload.ok) throw new Error(payload.description || "Telegram notification failed.");
}
function callbackHtml(message, ok = false) {
  const safe = String(message).replace(/[&<>"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[char]));
  return new Response(`<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>UNTRACED YouTube verification</title></head><body style="font:16px system-ui;max-width:560px;margin:48px auto;padding:0 20px"><h2>UNTRACED</h2><p>${safe}</p><p>You can return to Telegram now.</p></body></html>`, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" }, status: ok ? 200 : 400 });
}
function requiredConfig(env) {
  return Boolean(env.GOOGLE_OAUTH_CLIENT_ID && env.GOOGLE_OAUTH_CLIENT_SECRET &&
    env.YOUTUBE_OAUTH_REDIRECT_URI && env.YOUTUBE_TARGET_CHANNEL_ID);
}
export async function createYoutubeAuthorizationUrl(env, telegramUserId) {
  if (!requiredConfig(env)) throw new Error("Google OAuth configuration is incomplete.");
  if (!/^\d+$/.test(String(telegramUserId))) throw new Error("Invalid Telegram user.");
  const state = base64url(crypto.getRandomValues(new Uint8Array(32)));
  const now = new Date();
  const expires = new Date(now.getTime() + 10 * 60 * 1000).toISOString();
  await env.DB.prepare("INSERT INTO youtube_oauth_states (state_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)")
    .bind(await sha256(state), String(telegramUserId), now.toISOString(), expires).run();
  const url = new URL(GOOGLE_AUTHORIZE);
  url.search = new URLSearchParams({
    client_id: env.GOOGLE_OAUTH_CLIENT_ID,
    redirect_uri: env.YOUTUBE_OAUTH_REDIRECT_URI,
    response_type: "code",
    scope: YOUTUBE_SCOPE,
    state,
    access_type: "online",
    include_granted_scopes: "true"
  }).toString();
  return url.toString();
}
async function loadAndConsumeState(env, state) {
  if (!state || state.length > 200) return null;
  const hash = await sha256(state);
  const row = await env.DB.prepare("SELECT user_id, expires_at FROM youtube_oauth_states WHERE state_hash = ?")
    .bind(hash).first();
  if (!row) return null;
  await env.DB.prepare("DELETE FROM youtube_oauth_states WHERE state_hash = ?").bind(hash).run();
  if (Date.parse(row.expires_at) <= Date.now()) return null;
  return String(row.user_id);
}
async function fetchTargetSubscription(accessToken, targetChannelId) {
  let pageToken = "";
  for (let page = 0; page < 100; page += 1) {
    const url = new URL(YOUTUBE_SUBSCRIPTIONS);
    url.search = new URLSearchParams({ part: "snippet", mine: "true", maxResults: "50", ...(pageToken ? { pageToken } : {}) }).toString();
    const response = await fetch(url, { headers: { authorization: `Bearer ${accessToken}` } });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || `YouTube API returned HTTP ${response.status}`);
    if ((payload.items || []).some((item) => item?.snippet?.resourceId?.kind === "youtube#channel" && item?.snippet?.resourceId?.channelId === targetChannelId)) return true;
    if (!payload.nextPageToken) return false;
    pageToken = payload.nextPageToken;
  }
  throw new Error("Subscription list is unusually large. Please retry verification.");
}
export async function handleYoutubeOAuthCallback(request, env) {
  const url = new URL(request.url);
  if (!requiredConfig(env)) return callbackHtml("Google OAuth is not configured on this Worker yet.");
  let userId;
  try { userId = await loadAndConsumeState(env, url.searchParams.get("state")); }
  catch { return callbackHtml("Could not validate this verification session. Please restart from Telegram."); }
  if (!userId) return callbackHtml("This verification link is invalid or expired. Return to Telegram and try again.");
  const oauthError = url.searchParams.get("error");
  if (oauthError) {
    await notifyTelegram(env, Number(userId), "YouTube verification was cancelled or denied. You can retry from /start or request Admin approval.");
    return callbackHtml("Google authorization was cancelled. You can return to Telegram.");
  }
  const code = url.searchParams.get("code");
  if (!code) return callbackHtml("Google did not return an authorization code.");
  try {
    const tokenResponse = await fetch(GOOGLE_TOKEN, {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        code,
        client_id: env.GOOGLE_OAUTH_CLIENT_ID,
        client_secret: env.GOOGLE_OAUTH_CLIENT_SECRET,
        redirect_uri: env.YOUTUBE_OAUTH_REDIRECT_URI,
        grant_type: "authorization_code"
      })
    });
    const tokenPayload = await tokenResponse.json();
    if (!tokenResponse.ok || !tokenPayload.access_token) throw new Error(tokenPayload?.error_description || tokenPayload?.error || "Google token exchange failed.");
    const subscribed = await fetchTargetSubscription(tokenPayload.access_token, env.YOUTUBE_TARGET_CHANNEL_ID);
    await setSocialVerification(env, userId, "youtube", subscribed);
    await sendTelegramText(env, Number(userId), subscribed
      ? "YouTube subscription verified for UNTRACED. Instagram is still pending; request Admin approval if you want access now."
      : "Google login succeeded, but this account is not subscribed to UNTRACED yet. Subscribe, then run verification again. You can also request Admin approval.");
    return callbackHtml(subscribed ? "YouTube subscription verified successfully." : "We could not find an active subscription to UNTRACED on this Google account.", subscribed);
  } catch (error) {
    console.error("YouTube OAuth verification failed", error);
    await sendTelegramText(env, Number(userId), "YouTube verification could not be completed: " + String(error?.message || error).slice(0, 350) + ". Please retry or request Admin approval.");
    return callbackHtml("Verification could not be completed. Return to Telegram and try again.");
  }
}
