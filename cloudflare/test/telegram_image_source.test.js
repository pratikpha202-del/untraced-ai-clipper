import test from "node:test";
import assert from "node:assert/strict";
import { downloadTelegramSceneImage } from "../src/telegram_image_source.js";

test("downloads an existing Telegram scene image without regenerating it", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url: String(url), init });
    if (String(url).endsWith("/getFile")) {
      return new Response(JSON.stringify({ ok: true, result: { file_path: "photos/scene.png", file_size: 4 } }), {
        status: 200, headers: { "content-type": "application/json" }
      });
    }
    return new Response(new Uint8Array([137, 80, 78, 71]), {
      status: 200, headers: { "content-type": "image/png" }
    });
  };
  try {
    const bytes = await downloadTelegramSceneImage({ TELEGRAM_BOT_TOKEN: "test-token" }, "telegram-file-id");
    assert.deepEqual([...bytes], [137, 80, 78, 71]);
    assert.equal(calls.length, 2);
    assert.match(calls[0].url, /getFile$/);
    assert.equal(JSON.parse(calls[0].init.body).file_id, "telegram-file-id");
    assert.match(calls[1].url, /photos\/scene\.png$/);
  } finally { globalThis.fetch = originalFetch; }
});

test("rejects non-image Telegram source files", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url) => String(url).endsWith("/getFile")
    ? new Response(JSON.stringify({ ok: true, result: { file_path: "docs/source.pdf", file_size: 4 } }), { status: 200 })
    : new Response(new Uint8Array([1, 2, 3, 4]), { status: 200, headers: { "content-type": "application/pdf" } });
  try {
    await assert.rejects(downloadTelegramSceneImage({ TELEGRAM_BOT_TOKEN: "test-token" }, "file"), /not an image/);
  } finally { globalThis.fetch = originalFetch; }
});

test("rejects Telegram files larger than the private Drive image limit", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({ ok: true, result: { file_path: "photos/large.png", file_size: 16 * 1024 * 1024 } }), { status: 200 });
  try {
    await assert.rejects(downloadTelegramSceneImage({ TELEGRAM_BOT_TOKEN: "test-token" }, "large"), /15 MB/);
  } finally { globalThis.fetch = originalFetch; }
});

test("requires a configured bot token and source file id", async () => {
  await assert.rejects(downloadTelegramSceneImage({}, "file"), /bot token and file_id/);
});
