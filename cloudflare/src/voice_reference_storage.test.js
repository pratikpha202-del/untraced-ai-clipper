import test from "node:test";
import assert from "node:assert/strict";
import {
  deriveRenderUploadToken,
  encryptYoutubeToken
} from "./youtube_publishing.js";
import { handleRenderVoiceReferenceDownload } from "./voice_reference_storage.js";

function makeEnv(project) {
  const env = {
    GOOGLE_OAUTH_CLIENT_ID: "client-id",
    GOOGLE_OAUTH_CLIENT_SECRET: "client-secret",
    YOUTUBE_OAUTH_REDIRECT_URI: "https://worker.example/oauth/callback",
    YOUTUBE_PUBLISH_TOKEN_ENCRYPTION_KEY: btoa(String.fromCharCode(...new Uint8Array(32).fill(5))),
    DB: {
      prepare(sql) {
        return {
          bind() {
            return {
              first: async () => {
                if (/SELECT ciphertext FROM google_drive_tokens/.test(sql)) {
                  return { ciphertext: env.__ciphertext };
                }
                if (/SELECT user_id, project_json FROM projects/.test(sql)) {
                  return { user_id: "123456", project_json: JSON.stringify(project) };
                }
                return null;
              }
            };
          }
        };
      }
    },
    __ciphertext: ""
  };
  return env;
}

test("private owner voice reference download is owner-checked and SHA-256 verified", async () => {
  const project = {
    project_id: "project_1234567890123456",
    owner_user_id: "123456"
  };
  const env = makeEnv(project);
  env.__ciphertext = await encryptYoutubeToken(env, {
    access_token: "test-access-token",
    expires_at: Date.now() + 3600000
  });
  const bytes = new Uint8Array(512).fill(17);
  const digestBytes = await crypto.subtle.digest("SHA-256", bytes);
  const digest = [...new Uint8Array(digestBytes)]
    .map((value) => value.toString(16).padStart(2, "0")).join("");
  const originalFetch = globalThis.fetch;
  const requests = [];
  globalThis.fetch = async (url) => {
    const parsed = new URL(String(url));
    requests.push(parsed);
    if (parsed.pathname === "/drive/v3/files" && parsed.searchParams.get("q")?.includes("UNTRACED_PRIVATE_STORAGE")) {
      return Response.json({ files: [{ id: "private-folder", name: "UNTRACED_PRIVATE_STORAGE" }] });
    }
    if (parsed.pathname === "/drive/v3/files" && parsed.searchParams.get("q")?.includes("UNTRACED_voice_reference_90s.wav")) {
      return Response.json({ files: [{
        id: "voice-reference-id",
        name: "UNTRACED_voice_reference_90s.wav",
        size: String(bytes.byteLength),
        mimeType: "audio/wav"
      }] });
    }
    if (parsed.pathname === "/drive/v3/files/voice-reference-id" && parsed.searchParams.get("alt") === "media") {
      return new Response(bytes, { status: 200, headers: { "content-type": "audio/wav" } });
    }
    throw new Error("Unexpected Drive request: " + parsed.href);
  };
  try {
    const response = await handleRenderVoiceReferenceDownload(new Request(
      "https://worker.example/render-voice-reference?project_id=" + project.project_id + "&user_id=123456",
      { headers: { authorization: "Bearer " + await deriveRenderUploadToken(env) } }
    ), env);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("content-type"), "audio/wav");
    assert.equal(response.headers.get("cache-control"), "no-store");
    assert.equal(response.headers.get("x-content-sha256"), digest);
    assert.deepEqual(new Uint8Array(await response.arrayBuffer()), bytes);
    assert.equal(requests.length, 3);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("private owner voice reference download rejects invalid render token", async () => {
  const env = makeEnv({ project_id: "project_1234567890123456", owner_user_id: "123456" });
  const response = await handleRenderVoiceReferenceDownload(new Request(
    "https://worker.example/render-voice-reference?project_id=project_1234567890123456&user_id=123456",
    { headers: { authorization: "Bearer wrong-token" } }
  ), env);
  assert.equal(response.status, 401);
});
