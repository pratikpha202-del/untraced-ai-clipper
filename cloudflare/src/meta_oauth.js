import { encryptYoutubeToken } from "./youtube_publishing.js";

const META_AUTHORIZE = "https://www.facebook.com/v25.0/dialog/oauth";
const META_TOKEN = "https://graph.facebook.com/v25.0/oauth/access_token";
const META_GRAPH = "https://graph.facebook.com/v25.0";

function base64url(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}
async function sha256(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}
function config(env) {
  const value = {
    appId: String(env.META_APP_ID || ""),
    appSecret: String(env.META_APP_SECRET || ""),
    redirectUri: String(env.META_OAUTH_REDIRECT_URI || ""),
    graphVersion: String(env.META_GRAPH_API_VERSION || "v25.0")
  };
  if (!value.appId || !value.appSecret || !value.redirectUri) {
    throw new Error("Meta OAuth is not configured. Set META_APP_ID, META_APP_SECRET and META_OAUTH_REDIRECT_URI as Worker secrets/vars.");
  }
  return value;
}
function callbackPage(message, ok = false) {
  const safe = String(message).replace(/[&<>"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[char]));
  return new Response(`<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>UNTRACED Meta connection</title></head><body style="font:16px system-ui;max-width:560px;margin:48px auto;padding:0 20px"><h2>UNTRACED</h2><p>${safe}</p><p>Return to Telegram to continue.</p></body></html>`, { status: ok ? 200 : 400, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}
async function notifyTelegram(env, userId, message) {
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: Number(userId), text: String(message).slice(0, 3500) })
  });
  const payload = await response.json();
  if (!response.ok || !payload.ok) throw new Error(payload.description || "Telegram notification failed.");
}
export async function createMetaAuthorizationUrl(env, userId) {
  const cfg = config(env);
  if (!/^\d+$/.test(String(userId))) throw new Error("Invalid Telegram user.");
  const state = base64url(crypto.getRandomValues(new Uint8Array(32)));
  const now = new Date();
  await env.DB.prepare("INSERT INTO meta_oauth_states (state_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)")
    .bind(await sha256(state), String(userId), now.toISOString(), new Date(now.getTime() + 10 * 60 * 1000).toISOString()).run();
  const url = new URL(`https://www.facebook.com/${cfg.graphVersion}/dialog/oauth`);
  url.search = new URLSearchParams({
    client_id: cfg.appId,
    redirect_uri: cfg.redirectUri,
    response_type: "code",
    state,
    scope: "pages_show_list,pages_read_engagement,pages_manage_posts,pages_manage_metadata,business_management,instagram_basic,instagram_content_publish"
  }).toString();
  return url.toString();
}
export async function handleMetaOAuthCallback(request, env) {
  const url = new URL(request.url);
  const state = url.searchParams.get("state") || "";
  let userId = null;
  if (state && state.length <= 200) {
    const row = await env.DB.prepare("SELECT user_id, expires_at FROM meta_oauth_states WHERE state_hash = ?").bind(await sha256(state)).first();
    if (row) {
      await env.DB.prepare("DELETE FROM meta_oauth_states WHERE state_hash = ?").bind(await sha256(state)).run();
      if (Date.parse(row.expires_at) > Date.now()) userId = String(row.user_id);
    }
  }
  if (!userId) return null;
  if (url.searchParams.get("error")) {
    await notifyTelegram(env, userId, "Meta connection was cancelled. No content was published.");
    return callbackPage("Meta authorization was cancelled.");
  }
  const code = url.searchParams.get("code");
  if (!code) return callbackPage("Meta did not return an authorization code.");
  try {
    const cfg = config(env);
    const exchange = await fetch(`https://graph.facebook.com/${cfg.graphVersion}/oauth/access_token`, {
      method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ client_id: cfg.appId, client_secret: cfg.appSecret, redirect_uri: cfg.redirectUri, code })
    });
    const shortToken = await exchange.json();
    if (!exchange.ok || !shortToken.access_token) throw new Error(shortToken.error?.message || "Meta authorization-code exchange failed.");
    const longResponse = await fetch(`https://graph.facebook.com/${cfg.graphVersion}/oauth/access_token?` + new URLSearchParams({
      grant_type: "fb_exchange_token", client_id: cfg.appId, client_secret: cfg.appSecret, fb_exchange_token: shortToken.access_token
    }));
    const longToken = await longResponse.json();
    if (!longResponse.ok || !longToken.access_token) throw new Error(longToken.error?.message || "Meta long-lived token exchange failed.");
    const pagesUrl = new URL(`https://graph.facebook.com/${cfg.graphVersion}/me/accounts`);
    pagesUrl.search = new URLSearchParams({
      fields: "id,name,access_token,instagram_business_account{id,username},connected_instagram_account{id,username}",
      limit: "100",
      access_token: longToken.access_token
    }).toString();
    const pagesResponse = await fetch(pagesUrl);
    const pagesPayload = await pagesResponse.json();
    if (!pagesResponse.ok) throw new Error(pagesPayload.error?.message || "Could not read Facebook Pages. Grant pages_show_list and pages_read_engagement.");
    const pages = (pagesPayload.data || []).map((page) => ({
      ...page, instagram: page.instagram_business_account || page.connected_instagram_account || null
    })).filter((page) => page.id && page.access_token && page.instagram?.id);
    if (pages.length !== 1) {
      const detail = pages.length ? "More than one eligible Facebook Page is connected. Select one Page in the UNTRACED web settings, then retry Telegram connection." : "No eligible Page with a linked Instagram Professional account was returned. Check Page access, Instagram professional status and Meta permissions.";
      throw new Error(detail);
    }
    const page = pages[0];
    const encrypted = await encryptYoutubeToken(env, {
      user_access_token: longToken.access_token,
      page_access_token: page.access_token,
      page_id: String(page.id),
      page_name: String(page.name || ""),
      instagram_user_id: String(page.instagram.id),
      instagram_username: String(page.instagram.username || ""),
      scope: "pages_show_list,pages_read_engagement,pages_manage_posts,pages_manage_metadata,business_management,instagram_basic,instagram_content_publish"
    });
    await env.DB.prepare("INSERT INTO meta_social_tokens (user_id, ciphertext, page_id, instagram_user_id, page_name, instagram_username, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET ciphertext=excluded.ciphertext, page_id=excluded.page_id, instagram_user_id=excluded.instagram_user_id, page_name=excluded.page_name, instagram_username=excluded.instagram_username, updated_at=excluded.updated_at")
      .bind(userId, encrypted, String(page.id), String(page.instagram.id), String(page.name || ""), String(page.instagram.username || ""), new Date().toISOString()).run();
    await notifyTelegram(env, userId, "✅ Facebook Page + Instagram connected.\nFacebook Page: " + String(page.name || "Connected") + "\nInstagram: @" + String(page.instagram.username || "Professional account") + "\nCredentials encrypted in the existing UNTRACED token store. Nothing was published.");
    return callbackPage("Facebook Page and Instagram Professional account are connected securely. Return to Telegram.", true);
  } catch (error) {
    console.error("Meta OAuth callback failed", error);
    await notifyTelegram(env, userId, "Meta connection failed: " + String(error?.message || error).slice(0, 450) + ". No content was published.");
    return callbackPage("Meta connection could not be completed. Return to Telegram and check the required Page permissions.");
  }
}
