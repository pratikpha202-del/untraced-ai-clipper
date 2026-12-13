import test from "node:test";
import assert from "node:assert/strict";
import {
  deriveRenderUploadToken, encryptYoutubeToken,
  handleRenderDialogueAudioUpload, handleRenderDialogueAudioDownload
} from "./youtube_publishing.js";

function makeEnv(project) {
  const encryption = btoa(String.fromCharCode(...new Uint8Array(32).fill(5)));
  const statements = [];
  const env = {
    GOOGLE_OAUTH_CLIENT_ID: "client-id",
    GOOGLE_OAUTH_CLIENT_SECRET: "client-secret",
    YOUTUBE_OAUTH_REDIRECT_URI: "https://worker.example/oauth/callback",
    YOUTUBE_PUBLISH_TOKEN_ENCRYPTION_KEY: encryption,
    DB: {
      prepare(sql) {
        statements.push(sql);
        return {
          bind(...values) {
            return {
              first: async () => {
                if (/SELECT ciphertext FROM google_drive_tokens/.test(sql)) return { ciphertext: env.__ciphertext };
                if (/SELECT user_id, project_json FROM projects/.test(sql)) {
                  return { user_id: "123456", project_json: JSON.stringify(project) };
                }
                return null;
              },
              run: async () => ({ success: true, values })
            };
          }
        };
      }
    },
    __statements: statements
  };
  return env;
}

test("Mithi dialogue upload is owner-checked and saved as a private Drive checkpoint", async () => {
  const project = {
    project_id: "project_1234567890123456", owner_user_id: "123456",
    voice: { status: "ready", duration_seconds: 12 }
  };
  const env = makeEnv(project);
  env.__ciphertext = await encryptYoutubeToken(env, {
    access_token: "test-access", expires_at: Date.now() + 3600000
  });
  const originalFetch = globalThis.fetch;
  const requests = [];
  globalThis.fetch = async (url, options = {}) => {
    const parsed = new URL(String(url));
    requests.push({ parsed, options });
    if (parsed.pathname === "/drive/v3/files" && parsed.searchParams.has("q")) {
      return Response.json({ files: [{ id: "private-folder" }] });
    }
    if (parsed.pathname === "/upload/drive/v3/files" && parsed.searchParams.get("uploadType") === "multipart") {
      return Response.json({ id: "dialogue-drive-id", name: "dialogue.wav", size: "2048", mimeType: "audio/wav" });
    }
    throw new Error("Unexpected Drive request: " + parsed.href);
  };
  try {
    const form = new FormData();
    form.set("project_id", project.project_id);
    form.set("user_id", "123456");
    form.set("turns", "4");
    form.set("duration_seconds", "12");
    form.set("audio", new Blob([new Uint8Array(256)], { type: "audio/wav" }), "dialogue.wav");
    const response = await handleRenderDialogueAudioUpload(new Request("https://worker.example/render-dialogue-audio", {
      method: "POST", headers: { authorization: "Bearer " + await deriveRenderUploadToken(env) }, body: form
    }), env);
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(body.drive_file_id, "dialogue-drive-id");
    assert.ok(requests.some(item => item.options.body instanceof FormData));
    assert.ok(env.__statements.some(sql => /UPDATE projects SET updated_at/.test(sql)));
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Mithi dialogue download is bound to the owning project's saved Drive file", async () => {
  const bytes = new Uint8Array(256).fill(3);
  const digest = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))]
    .map(value => value.toString(16).padStart(2, "0")).join("");
  const project = {
    project_id: "project_1234567890123456", owner_user_id: "123456",
    voice: { character_dialogue: { provider: "Mithi v1 Edge", drive_file_id: "dialogue-drive-id", sha256: digest } }
  };
  const env = makeEnv(project);
  env.__ciphertext = await encryptYoutubeToken(env, {
    access_token: "test-access", expires_at: Date.now() + 3600000
  });
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const parsed = new URL(String(url));
    if (parsed.pathname === "/drive/v3/files/dialogue-drive-id") {
      return new Response(bytes, { status: 200, headers: { "content-type": "audio/wav" } });
    }
    throw new Error("Unexpected Drive request: " + parsed.href);
  };
  try {
    const response = await handleRenderDialogueAudioDownload(new Request(
      "https://worker.example/render-dialogue-audio?project_id=" + project.project_id + "&user_id=123456",
      { headers: { authorization: "Bearer " + await deriveRenderUploadToken(env) } }
    ), env);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("x-content-sha256"), digest);
    assert.deepEqual(new Uint8Array(await response.arrayBuffer()), bytes);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
