import test from "node:test";
import assert from "node:assert/strict";
import { encryptYoutubeToken, uploadPrivateDriveImage } from "./youtube_publishing.js";

test("private Drive scene upload reuses an existing checkpoint with the same SHA-256", async () => {
  const env = {
    YOUTUBE_PUBLISH_TOKEN_ENCRYPTION_KEY: btoa(String.fromCharCode(...new Uint8Array(32).fill(7))),
    DB: {
      prepare(sql) {
        assert.match(sql, /SELECT ciphertext FROM google_drive_tokens/);
        return { bind(userId) {
          assert.equal(userId, "123456");
          return { first: async () => ({ ciphertext }) };
        }};
      }
    }
  };
  const ciphertext = await encryptYoutubeToken(env, {
    access_token: "test-access-token", expires_at: Date.now() + 3600000
  });
  const originalFetch = globalThis.fetch;
  const requests = [];
  const bytes = new Uint8Array([0xff, 0xd8, 0xff, 0x01, 0x02, 0x03]);
  const digestBytes = await crypto.subtle.digest("SHA-256", bytes);
  const digest = [...new Uint8Array(digestBytes)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  globalThis.fetch = async (url, options = {}) => {
    const parsed = new URL(String(url));
    requests.push({ url: parsed, options });
    if (parsed.pathname === "/drive/v3/files" && parsed.searchParams.get("q")?.includes("UNTRACED_PRIVATE_STORAGE")) {
      return Response.json({ files: [{ id: "private-folder-id", name: "UNTRACED_PRIVATE_STORAGE" }] });
    }
    if (parsed.pathname === "/drive/v3/files" && parsed.searchParams.has("q")) {
      assert.ok(parsed.searchParams.get("q").includes(digest));
      return Response.json({ files: [{
        id: "existing-scene-file", name: "scene-001.jpg", size: String(bytes.byteLength),
        appProperties: { untraced_sha256: digest }
      }] });
    }
    throw new Error("Unexpected Drive request: " + parsed.href);
  };
  try {
    const result = await uploadPrivateDriveImage(
      env, "123456", "project_1234567890123456", 1, bytes
    );
    assert.equal(result.drive_file_id, "existing-scene-file");
    assert.equal(result.reused_existing, true);
    assert.equal(result.sha256, digest);
    assert.equal(requests.length, 2, "must not initialize or upload a duplicate file");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("private Drive scene upload fails closed when duplicate matching checkpoints exist", async () => {
  const env = {
    YOUTUBE_PUBLISH_TOKEN_ENCRYPTION_KEY: btoa(String.fromCharCode(...new Uint8Array(32).fill(9))),
    DB: { prepare() { return { bind() { return { first: async () => ({ ciphertext }) }; }}; } }
  };
  const ciphertext = await encryptYoutubeToken(env, {
    access_token: "test-access-token", expires_at: Date.now() + 3600000
  });
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const parsed = new URL(String(url));
    if (parsed.searchParams.get("q")?.includes("UNTRACED_PRIVATE_STORAGE")) {
      return Response.json({ files: [{ id: "private-folder-id" }] });
    }
    return Response.json({ files: [{ id: "one" }, { id: "two" }] });
  };
  try {
    await assert.rejects(
      uploadPrivateDriveImage(env, "123456", "project_1234567890123456", 1, new Uint8Array([1, 2, 3])),
      /duplicate matching scene checkpoints/
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});
