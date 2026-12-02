import test from "node:test";
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { encryptYoutubeToken, decryptYoutubeToken, createYoutubePublishAuthorizationUrl } from "../src/youtube_publishing.js";

test("YouTube refresh tokens are encrypted at rest and can be decrypted", async () => {
  const env = { YOUTUBE_PUBLISH_TOKEN_ENCRYPTION_KEY: randomBytes(32).toString("base64") };
  const secret = { access_token: "access-secret", refresh_token: "refresh-secret", expires_at: 123456 };
  const ciphertext = await encryptYoutubeToken(env, secret);
  assert.equal(ciphertext.includes("refresh-secret"), false);
  assert.deepEqual(await decryptYoutubeToken(env, ciphertext), secret);
});

test("YouTube publishing OAuth requests upload scope and stores only a state hash", async () => {
  const statements = [];
  const env = {
    GOOGLE_OAUTH_CLIENT_ID: "client-id",
    GOOGLE_OAUTH_CLIENT_SECRET: "client-secret",
    YOUTUBE_OAUTH_REDIRECT_URI: "https://worker.example/oauth/youtube/callback",
    DB: { prepare(sql) { return { bind(...values) { statements.push({ sql, values }); return { run: async () => ({ success: true }) }; } }; } }
  };
  const url = new URL(await createYoutubePublishAuthorizationUrl(env, "12345"));
  assert.equal(url.searchParams.get("scope"), "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/drive.file");
  assert.equal(url.searchParams.get("access_type"), "offline");
  assert.equal(url.searchParams.get("prompt"), "consent");
  assert.equal(statements.length, 1);
  assert.notEqual(statements[0].values[0], url.searchParams.get("state"));
  assert.equal(statements[0].values[1], "12345");
});

import { deriveRenderUploadToken } from "../src/youtube_publishing.js";

test("render upload authentication derives from the existing Google OAuth secret", async () => {
  const token = await deriveRenderUploadToken({ GOOGLE_OAUTH_CLIENT_SECRET: "private-oauth-secret" });
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V1:private-oauth-secret"));
  const expected = [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  assert.equal(token, expected);
  assert.equal(await deriveRenderUploadToken({}), "");
});
