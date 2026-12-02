export const SOCIAL_LINKS = {
  instagram: "https://www.instagram.com/pratik.untraced/",
  youtube: "https://www.youtube.com/@Pratikuntraced"
};

export function adminUserId(env = {}) {
  const configured = String(env.TELEGRAM_ADMIN_USER_IDS || env.TELEGRAM_ALLOWED_USER_IDS || "")
    .split(",").map((value) => value.trim()).filter((value) => /^\d+$/.test(value));
  return configured[0] || "";
}

export function isAdmin(env, userId) {
  return Boolean(adminUserId(env) && String(userId) === adminUserId(env));
}

export function hasVerifiedSocials(access) {
  return access?.instagram_status === "verified" && access?.youtube_status === "verified";
}

export function canUseBot(access, admin = false) {
  return Boolean(admin || access?.access_status === "approved");
}

export async function getUserAccess(env, userId) {
  return env.DB.prepare(
    "SELECT user_id, access_status, instagram_status, youtube_status, created_at, updated_at, approved_at FROM telegram_user_access WHERE user_id = ?"
  ).bind(String(userId)).first();
}

export async function ensureUserAccess(env, userId) {
  const now = new Date().toISOString();
  await env.DB.prepare(
    "INSERT OR IGNORE INTO telegram_user_access (user_id, access_status, instagram_status, youtube_status, created_at, updated_at) VALUES (?, 'pending', 'pending', 'pending', ?, ?)"
  ).bind(String(userId), now, now).run();
  return getUserAccess(env, userId);
}

// Only a trusted provider-verification callback may call this function.
// Never call it from a Telegram button or user-supplied claim.
export async function setSocialVerification(env, userId, platform, verified) {
  if (!["instagram", "youtube"].includes(platform)) throw new Error("Unsupported social platform.");
  const column = platform === "instagram" ? "instagram_status" : "youtube_status";
  const status = verified === true ? "verified" : "pending";
  await ensureUserAccess(env, userId);
  await env.DB.prepare(
    `UPDATE telegram_user_access SET ${column} = ?, updated_at = ? WHERE user_id = ?`
  ).bind(status, new Date().toISOString(), String(userId)).run();
  const access = await getUserAccess(env, userId);
  if (hasVerifiedSocials(access)) {
    const now = new Date().toISOString();
    await env.DB.prepare(
      "UPDATE telegram_user_access SET access_status = 'approved', approved_at = ?, updated_at = ? WHERE user_id = ?"
    ).bind(now, now, String(userId)).run();
    await env.DB.prepare(
      "UPDATE telegram_admin_approval_requests SET status = 'closed_auto', reviewed_at = ? WHERE user_id = ? AND status = 'pending'"
    ).bind(now, String(userId)).run();
    return { ...access, access_status: "approved", approved_at: now };
  }
  return access;
}

export async function requestAdminApproval(env, user) {
  const userId = String(user?.id || "");
  if (!/^\d+$/.test(userId)) throw new Error("A valid Telegram user ID is required.");
  await ensureUserAccess(env, userId);
  const existing = await env.DB.prepare(
    "SELECT request_id, user_id, status, created_at FROM telegram_admin_approval_requests WHERE user_id = ? AND status = 'pending'"
  ).bind(userId).first();
  if (existing) return { created: false, request: existing };
  const request = {
    request_id: crypto.randomUUID(),
    user_id: userId,
    username: String(user.username || "").slice(0, 64),
    first_name: String(user.first_name || "").slice(0, 128),
    status: "pending",
    created_at: new Date().toISOString()
  };
  await env.DB.prepare(
    "INSERT OR IGNORE INTO telegram_admin_approval_requests (request_id, user_id, username, first_name, status, created_at) VALUES (?, ?, ?, ?, 'pending', ?)"
  ).bind(request.request_id, request.user_id, request.username, request.first_name, request.created_at).run();
  const saved = await env.DB.prepare(
    "SELECT request_id, user_id, status, created_at FROM telegram_admin_approval_requests WHERE user_id = ? AND status = 'pending'"
  ).bind(userId).first();
  return { created: saved?.request_id === request.request_id, request: saved || request };
}

export async function listPendingAdminRequests(env) {
  const result = await env.DB.prepare(
    "SELECT request_id, user_id, username, first_name, created_at FROM telegram_admin_approval_requests WHERE status = 'pending' ORDER BY created_at ASC LIMIT 50"
  ).all();
  return result?.results || [];
}

export async function reviewAdminRequest(env, userId, decision) {
  if (!["approved", "rejected"].includes(decision)) throw new Error("Invalid approval decision.");
  const id = String(userId);
  const pending = await env.DB.prepare(
    "SELECT request_id FROM telegram_admin_approval_requests WHERE user_id = ? AND status = 'pending' ORDER BY created_at DESC LIMIT 1"
  ).bind(id).first();
  if (!pending) return false;
  const now = new Date().toISOString();
  await env.DB.prepare(
    "UPDATE telegram_admin_approval_requests SET status = ?, reviewed_at = ? WHERE user_id = ? AND status = 'pending'"
  ).bind(decision, now, id).run();
  await env.DB.prepare(
    "UPDATE telegram_user_access SET access_status = ?, approved_at = ?, updated_at = ? WHERE user_id = ?"
  ).bind(decision, decision === "approved" ? now : null, now, id).run();
  return true;
}
