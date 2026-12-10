import test from "node:test";
import assert from "node:assert/strict";
import { driveApiFetch, encryptYoutubeToken, decryptYoutubeToken } from "../src/youtube_publishing.js";

const SECRET = "drive-auth-regression-test-secret";
const USER_ID = "123456789";

function makeEnv(initialToken) {
  let ciphertext = initialToken;
  const updates = [];
  return {
    GOOGLE_OAUTH_CLIENT_ID: "test-client-id",
    GOOGLE_OAUTH_CLIENT_SECRET: SECRET,
    YOUTUBE_OAUTH_REDIRECT_URI: "https://worker.example/oauth/callback",
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            if (sql.startsWith("SELECT ciphertext FROM google_drive_tokens")) {
              return { first: async () => ({ ciphertext }) };
            }
            if (sql.startsWith("UPDATE google_drive_tokens")) {
              return { run: async () => { ciphertext = values[0]; updates.push(values); } };
            }
            throw new Error("Unexpected SQL in test: " + sql);
          }
        };
      }
    },
    readToken: async () => decryptYoutubeToken({ GOOGLE_OAUTH_CLIENT_SECRET: SECRET }, ciphertext),
    updates
  };
}

test("Drive API 401 forces one refresh and retries with the new access token", async () => {
  const initial = await encryptYoutubeToken({ GOOGLE_OAUTH_CLIENT_SECRET: SECRET }, {
    access_token: "stale-access-token",
    refresh_token: "valid-refresh-token",
    expires_at: Date.now() + 30 * 60 * 1000,
    scope: "https://www.googleapis.com/auth/drive.file"
  });
  const env = makeEnv(initial);
  const originalFetch = globalThis.fetch;
  const seen = [];
  let refreshCalls = 0;
  try {
    globalThis.fetch = async (url, init = {}) => {
      if (String(url) === "https://oauth2.googleapis.com/token") {
        refreshCalls += 1;
        assert.equal(new URLSearchParams(init.body).get("refresh_token"), "valid-refresh-token");
        return Response.json({ access_token: "fresh-access-token", expires_in: 3600 });
      }
      seen.push(new Headers(init.headers).get("authorization"));
      if (seen.length === 1) return new Response("unauthorized", { status: 401 });
      return Response.json({ files: [{ id: "private-drive-folder" }] });
    };
    const response = await driveApiFetch(env, USER_ID, "https://www.googleapis.com/drive/v3/files");
    assert.equal(response.status, 200);
    assert.deepEqual(seen, ["Bearer stale-access-token", "Bearer fresh-access-token"]);
    assert.equal(refreshCalls, 1);
    assert.equal(env.updates.length, 1);
    assert.equal((await env.readToken()).access_token, "fresh-access-token");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("a revoked Drive refresh grant fails with a clear reconnect instruction", async () => {
  const initial = await encryptYoutubeToken({ GOOGLE_OAUTH_CLIENT_SECRET: SECRET }, {
    access_token: "stale-access-token",
    refresh_token: "revoked-refresh-token",
    expires_at: Date.now() + 30 * 60 * 1000,
    scope: "https://www.googleapis.com/auth/drive.file"
  });
  const env = makeEnv(initial);
  const originalFetch = globalThis.fetch;
  let driveCalls = 0;
  try {
    globalThis.fetch = async (url) => {
      if (String(url) === "https://oauth2.googleapis.com/token") {
        return Response.json({ error: "invalid_grant", error_description: "Token has been expired or revoked." }, { status: 400 });
      }
      driveCalls += 1;
      return new Response("unauthorized", { status: 401 });
    };
    await assert.rejects(
      driveApiFetch(env, USER_ID, "https://www.googleapis.com/drive/v3/files"),
      /Reconnect with \/connectdrive/
    );
    assert.equal(driveCalls, 1);
    assert.equal(env.updates.length, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
