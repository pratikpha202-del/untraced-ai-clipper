const TELEGRAM_API = "https://api.telegram.org";
const MAX_PRIVATE_IMAGE_BYTES = 15 * 1024 * 1024;

export async function downloadTelegramSceneImage(env, fileId) {
  const token = String(env?.TELEGRAM_BOT_TOKEN || "");
  const id = String(fileId || "");
  if (!token || !id) throw new Error("Telegram source image requires a bot token and file_id.");

  const metadataResponse = await fetch(`${TELEGRAM_API}/bot${token}/getFile`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ file_id: id })
  });
  let metadata;
  try { metadata = await metadataResponse.json(); }
  catch { throw new Error("Telegram getFile returned an unreadable response."); }
  if (!metadataResponse.ok || !metadata?.ok || !metadata?.result?.file_path) {
    throw new Error("Telegram source image could not be resolved: " + String(metadata?.description || metadataResponse.status));
  }
  const fileSize = Number(metadata.result.file_size || 0);
  if (fileSize > MAX_PRIVATE_IMAGE_BYTES) {
    throw new Error("Telegram source image exceeds the 15 MB private Drive image limit.");
  }
  const filePath = String(metadata.result.file_path);
  if (filePath.startsWith("/") || filePath.includes("..") || filePath.includes("\\") || /^https?:/i.test(filePath)) {
    throw new Error("Telegram returned an invalid source image path.");
  }
  const response = await fetch(`${TELEGRAM_API}/file/bot${token}/${filePath}`);
  if (!response.ok) throw new Error("Telegram source image download failed (HTTP " + response.status + ").");
  const contentType = String(response.headers.get("content-type") || "").toLowerCase();
  if (!contentType.startsWith("image/")) throw new Error("Telegram source file is not an image.");
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (!bytes.byteLength) throw new Error("Telegram source image is empty.");
  if (bytes.byteLength > MAX_PRIVATE_IMAGE_BYTES) throw new Error("Telegram source image exceeds the 15 MB private Drive image limit.");
  return bytes;
}
