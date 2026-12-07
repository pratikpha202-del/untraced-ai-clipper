import test from "node:test";
import assert from "node:assert/strict";
import { downloadTelegramSceneImage, isUnsupportedTelegramImageError, selectSceneImageSource } from "../src/telegram_image_source.js";

const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

test("downloads an existing Telegram scene image without regenerating it", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url: String(url), init });
    if (String(url).endsWith("/getFile")) return new Response(JSON.stringify({ ok: true, result: { file_path: "photos/scene.png", file_size: PNG_SIGNATURE.length } }), { status: 200, headers: { "content-type": "application/json" } });
    return new Response(new Uint8Array(PNG_SIGNATURE), { status: 200, headers: { "content-type": "image/png" } });
  };
  try {
    const bytes = await downloadTelegramSceneImage({ TELEGRAM_BOT_TOKEN: "test-token" }, "telegram-file-id");
    assert.deepEqual([...bytes], PNG_SIGNATURE);
    assert.equal(calls.length, 2);
    assert.match(calls[0].url, /getFile$/);
    assert.equal(JSON.parse(calls[0].init.body).file_id, "telegram-file-id");
    assert.match(calls[1].url, /photos\/scene\.png$/);
  } finally { globalThis.fetch = originalFetch; }
});

test("accepts valid image bytes when Telegram returns a generic binary content type", async () => {
  const originalFetch = globalThis.fetch;
  const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10]);
  globalThis.fetch = async (url) => String(url).endsWith("/getFile")
    ? new Response(JSON.stringify({ ok: true, result: { file_path: "documents/scene.jpg", file_size: jpeg.length } }), { status: 200 })
    : new Response(jpeg, { status: 200, headers: { "content-type": "application/octet-stream" } });
  try {
    const bytes = await downloadTelegramSceneImage({ TELEGRAM_BOT_TOKEN: "test-token" }, "jpeg-file");
    assert.deepEqual([...bytes], [...jpeg]);
  } finally { globalThis.fetch = originalFetch; }
});

test("rejects non-image bytes even when the response claims image MIME", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url) => String(url).endsWith("/getFile")
    ? new Response(JSON.stringify({ ok: true, result: { file_path: "docs/source.pdf", file_size: 8 } }), { status: 200 })
    : new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d, 0x31, 0x2e, 0x37]), { status: 200, headers: { "content-type": "image/png" } });
  try {
    await assert.rejects(downloadTelegramSceneImage({ TELEGRAM_BOT_TOKEN: "test-token" }, "file"), /not a supported image/);
  } finally { globalThis.fetch = originalFetch; }
});

test("rejects Telegram files larger than the private Drive image limit", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({ ok: true, result: { file_path: "photos/large.png", file_size: 16 * 1024 * 1024 } }), { status: 200 });
  try { await assert.rejects(downloadTelegramSceneImage({ TELEGRAM_BOT_TOKEN: "test-token" }, "large"), /15 MB/); }
  finally { globalThis.fetch = originalFetch; }
});

test("requires a configured bot token and source file id", async () => {
  await assert.rejects(downloadTelegramSceneImage({}, "file"), /bot token and file_id/);
});

test("classifies only explicit unsupported-image errors for safe regeneration", () => {
  assert.equal(isUnsupportedTelegramImageError(new Error("Telegram source file is not an image.")), true);
  assert.equal(isUnsupportedTelegramImageError(new Error("Telegram source file is not a supported image (PNG, JPEG or WebP).")), true);
  assert.equal(isUnsupportedTelegramImageError(new Error("Telegram source image download failed (HTTP 503).")), false);
});


test("prefers a private Drive image and falls back to Telegram only when Drive is absent", () => {
  assert.deepEqual(selectSceneImageSource({ drive_file_id: "drive-file-123456789", image_file_id: "telegram-id" }), {
    type: "private_google_drive", file_id: "drive-file-123456789"
  });
  assert.deepEqual(selectSceneImageSource({ image_file_id: "telegram-id" }), {
    type: "telegram", file_id: "telegram-id"
  });
  assert.equal(selectSceneImageSource({}), null);
});


test("reuses nested durable scene image checkpoints written by production recovery", () => {
  assert.deepEqual(selectSceneImageSource({
    source_image_checkpoint: { drive_file_id: "nested-drive-file-123" }
  }), {
    type: "private_google_drive", file_id: "nested-drive-file-123"
  });
  assert.deepEqual(selectSceneImageSource({
    source_image_checkpoint: { image_file_id: "nested-telegram-file-456" }
  }), {
    type: "telegram", file_id: "nested-telegram-file-456"
  });
  assert.deepEqual(selectSceneImageSource({
    drive_file_id: "legacy-drive-id",
    source_image_checkpoint: { drive_file_id: "nested-drive-id" }
  }), {
    type: "private_google_drive", file_id: "legacy-drive-id"
  });
});
