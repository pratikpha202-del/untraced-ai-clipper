import test from "node:test";
import assert from "node:assert/strict";
import {
  adminUserId, isAdmin, hasVerifiedSocials, canUseBot, SOCIAL_LINKS,
  ensureUserAccess, requestAdminApproval, listPendingAdminRequests,
  reviewAdminRequest, setSocialVerification
} from "../src/access.js";

class MemoryD1 {
  constructor() { this.users = new Map(); this.requests = []; }
  prepare(sql) {
    const db = this;
    let args = [];
    return {
      bind(...values) { args = values; return this; },
      async first() {
        if (sql.includes("FROM telegram_user_access")) return db.users.get(String(args[0])) || null;
        if (sql.includes("FROM telegram_admin_approval_requests")) {
          return db.requests.find((r) => r.user_id === String(args[0]) && r.status === "pending") || null;
        }
        return null;
      },
      async all() {
        if (sql.includes("FROM telegram_admin_approval_requests")) {
          return { results: db.requests.filter((r) => r.status === "pending").slice(0, 50) };
        }
        return { results: [] };
      },
      async run() {
        if (sql.startsWith("INSERT OR IGNORE INTO telegram_user_access")) {
          if (!db.users.has(String(args[0]))) db.users.set(String(args[0]), {
            user_id: String(args[0]), access_status: "pending", instagram_status: "pending",
            youtube_status: "pending", created_at: args[1], updated_at: args[2], approved_at: null
          });
        } else if (sql.startsWith("UPDATE telegram_user_access SET instagram_status")) {
          const user = db.users.get(String(args[2])); if (user) user.instagram_status = args[0];
        } else if (sql.startsWith("UPDATE telegram_user_access SET youtube_status")) {
          const user = db.users.get(String(args[2])); if (user) user.youtube_status = args[0];
        } else if (sql.includes("SET access_status = 'approved'")) {
          const user = db.users.get(String(args[2]));
          if (user) Object.assign(user, { access_status: "approved", approved_at: args[0], updated_at: args[1] });
        } else if (sql.startsWith("INSERT OR IGNORE INTO telegram_admin_approval_requests")) {
          if (!db.requests.some((r) => r.user_id === String(args[1]) && r.status === "pending")) {
            db.requests.push({ request_id: args[0], user_id: String(args[1]), username: args[2], first_name: args[3], status: "pending", created_at: args[4] });
          }
        } else if (sql.startsWith("UPDATE telegram_admin_approval_requests SET status = 'closed_auto'")) {
          for (const r of db.requests) if (r.user_id === String(args[1]) && r.status === "pending") r.status = "closed_auto";
        } else if (sql.startsWith("UPDATE telegram_admin_approval_requests SET status = ?")) {
          for (const r of db.requests) if (r.user_id === String(args[2]) && r.status === "pending") r.status = args[0];
        } else if (sql.startsWith("UPDATE telegram_user_access SET access_status = ?")) {
          const user = db.users.get(String(args[3]));
          if (user) Object.assign(user, { access_status: args[0], approved_at: args[1], updated_at: args[2] });
        }
        return { success: true };
      }
    };
  }
}

test("only the configured primary Telegram account is admin", () => {
  const env = { TELEGRAM_ADMIN_USER_IDS: "111,222", TELEGRAM_ALLOWED_USER_IDS: "333" };
  assert.equal(adminUserId(env), "111");
  assert.equal(isAdmin(env, "111"), true);
  assert.equal(isAdmin(env, "222"), false);
  assert.equal(isAdmin(env, "333"), false);
});

test("legacy allowlist remains the fallback single admin identity", () => {
  assert.equal(isAdmin({ TELEGRAM_ALLOWED_USER_IDS: "777" }, "777"), true);
  assert.equal(isAdmin({}, "777"), false);
});

test("social claims are not verification; both trusted statuses must be verified", () => {
  assert.equal(hasVerifiedSocials({ instagram_status: "claimed", youtube_status: "claimed" }), false);
  assert.equal(hasVerifiedSocials({ instagram_status: "verified", youtube_status: "pending" }), false);
  assert.equal(hasVerifiedSocials({ instagram_status: "verified", youtube_status: "verified" }), true);
});

test("unapproved public users remain gated; approved users and the admin can use the bot", () => {
  assert.equal(canUseBot({ access_status: "pending" }), false);
  assert.equal(canUseBot({ access_status: "rejected" }), false);
  assert.equal(canUseBot({ access_status: "approved" }), true);
  assert.equal(canUseBot(null, true), true);
});

test("social links are the user's supplied UNTRACED profiles", () => {
  assert.equal(SOCIAL_LINKS.instagram, "https://www.instagram.com/pratik.untraced/");
  assert.equal(SOCIAL_LINKS.youtube, "https://www.youtube.com/@Pratikuntraced");
});

test("admin sees no request until a public user explicitly asks for approval", async () => {
  const env = { DB: new MemoryD1() };
  await ensureUserAccess(env, "9001");
  assert.deepEqual(await listPendingAdminRequests(env), []);
  const submitted = await requestAdminApproval(env, { id: 9001, username: "public_user", first_name: "Public" });
  assert.equal(submitted.created, true);
  assert.equal((await listPendingAdminRequests(env)).length, 1);
  const duplicate = await requestAdminApproval(env, { id: 9001, username: "public_user" });
  assert.equal(duplicate.created, false);
});

test("two trusted social verifications auto-approve; one alone does not", async () => {
  const env = { DB: new MemoryD1() };
  await ensureUserAccess(env, "9002");
  let access = await setSocialVerification(env, "9002", "instagram", true);
  assert.equal(access.access_status, "pending");
  access = await setSocialVerification(env, "9002", "youtube", true);
  assert.equal(access.access_status, "approved");
  assert.equal(access.instagram_status, "verified");
  assert.equal(access.youtube_status, "verified");
});

test("admin approval/rejection changes only the requested user's access", async () => {
  const env = { DB: new MemoryD1() };
  await requestAdminApproval(env, { id: 9003 });
  assert.equal(await reviewAdminRequest(env, "9003", "approved"), true);
  assert.equal((await ensureUserAccess(env, "9003")).access_status, "approved");
  assert.equal(await reviewAdminRequest(env, "9003", "rejected"), false);
  await requestAdminApproval(env, { id: 9004 });
  assert.equal(await reviewAdminRequest(env, "9004", "rejected"), true);
  assert.equal((await ensureUserAccess(env, "9004")).access_status, "rejected");
});
