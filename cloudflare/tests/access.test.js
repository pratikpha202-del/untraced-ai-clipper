import test from "node:test";
import assert from "node:assert/strict";
import { adminUserId, isAdmin, hasVerifiedSocials, canUseBot, SOCIAL_LINKS } from "../src/access.js";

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

test("the configured social links are the user's supplied UNTRACED profiles", () => {
  assert.equal(SOCIAL_LINKS.instagram, "https://www.instagram.com/pratik.untraced/");
  assert.equal(SOCIAL_LINKS.youtube, "https://www.youtube.com/@Pratikuntraced");
});
