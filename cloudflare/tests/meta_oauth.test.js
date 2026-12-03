import test from "node:test";
import assert from "node:assert/strict";
import { createMetaAuthorizationUrl } from "../src/meta_oauth.js";

function fakeEnv() {
  const inserts = [];
  return {
    inserts,
    META_APP_ID: "test-meta-app",
    META_APP_SECRET: "test-meta-secret",
    META_OAUTH_REDIRECT_URI: "https://untraced.example/oauth/meta/callback",
    META_GRAPH_API_VERSION: "v25.0",
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            return { run: async () => { inserts.push({ sql, values }); return {}; } };
          }
        };
      }
    }
  };
}

test("Meta authorization URL requests Page and Instagram publishing scopes with one-time state", async () => {
  const env = fakeEnv();
  const url = new URL(await createMetaAuthorizationUrl(env, "123456789"));
  assert.equal(url.hostname, "www.facebook.com");
  assert.equal(url.pathname, "/v25.0/dialog/oauth");
  assert.equal(url.searchParams.get("client_id"), "test-meta-app");
  assert.equal(url.searchParams.get("redirect_uri"), env.META_OAUTH_REDIRECT_URI);
  const scopes = new Set(url.searchParams.get("scope").split(","));
  for (const scope of ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "pages_manage_metadata", "business_management", "instagram_basic", "instagram_content_publish"]) {
    assert.ok(scopes.has(scope), "missing " + scope);
  }
  assert.ok(url.searchParams.get("state").length >= 40);
  assert.equal(env.inserts.length, 1);
  assert.match(env.inserts[0].sql, /meta_oauth_states/);
  assert.notEqual(env.inserts[0].values[0], url.searchParams.get("state"), "only the state hash is persisted");
  assert.equal(env.inserts[0].values[1], "123456789");
});

test("Meta authorization rejects invalid Telegram user IDs", async () => {
  await assert.rejects(() => createMetaAuthorizationUrl(fakeEnv(), "123x"), /Invalid Telegram user/);
});

test("Meta authorization fails closed when app credentials are missing", async () => {
  const env = fakeEnv();
  env.META_APP_SECRET = "";
  await assert.rejects(() => createMetaAuthorizationUrl(env, "123456789"), /Meta OAuth is not configured/);
});
