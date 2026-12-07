const TELEGRAM_API = "https://api.telegram.org";
const MAX_PRIVATE_IMAGE_BYTES = 15 * 1024 * 1024;

export function isUnsupportedTelegramImageError(error) {
  return /not a supported image|not an image/i.test(String(error?.message || error || ""));
}

// Prefer the durable private Drive copy; support both legacy top-level IDs and
// nested source checkpoints written by the production recovery workflow.
export function selectSceneImageSource(scene) {
  const driveFileId = scene?.drive_file_id || scene?.source_image_checkpoint?.drive_file_id;
  if (driveFileId) return { type: "private_google_drive", file_id: String(driveFileId) };
  const telegramFileId = scene?.image_file_id || scene?.source_image_checkpoint?.image_file_id;
  if (telegramFileId) return { type: "telegram", file_id: String(telegramFileId) };
  return null;
}

function detectImageMime(bytes) {
  if (bytes.length >= 8 &&
      bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47 &&
      bytes[4] === 0x0d && bytes[5] === 0x0a && bytes[6] === 0x1a && bytes[7] === 0x0a) return "image/png";
  if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return "image/jpeg";
  if (bytes.length >= 12 &&
      bytes[0] === 0x52 && bytes[1] === 0x49 && bytes[2] === 0x46 && bytes[3] === 0x46 &&
      bytes[8] === 0x57 && bytes[9] === 0x45 && bytes[10] === 0x42 && bytes[11] === 0x50) return "image/webp";
  return null;
}

export async function downloadTelegramSceneImage(env, fileId) {
  const token = String(env?.TELEGRAM_BOT_TOKEN || "");
  const id = String(fileId || "");
  if (!token || !id) throw new Error("Telegram source image requires a bot token and file_id.");

  const metadataResponse = await fetch(`${TELEGRAM_API}/bot${token}/getFile`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ file_id: id })
  });
  let metadata;
  try { metadata = await metadataResponse.json(); }
  catch { throw new Error("Telegram getFile returned an unreadable response."); }
  if (!metadataResponse.ok || !metadata?.ok || !metadata?.result?.file_path) {
    throw new Error("Telegram source image could not be resolved: " + String(metadata?.description || metadataResponse.status));
  }
  const fileSize = Number(metadata.result.file_size || 0);
  if (fileSize > MAX_PRIVATE_IMAGE_BYTES) throw new Error("Telegram source image exceeds the 15 MB private Drive image limit.");
  const filePath = String(metadata.result.file_path);
  if (filePath.startsWith("/") || filePath.includes("..") || filePath.includes("\\") || /^https?:/i.test(filePath)) {
    throw new Error("Telegram returned an invalid source image path.");
  }
  const response = await fetch(`${TELEGRAM_API}/file/bot${token}/${filePath}`);
  if (!response.ok) throw new Error("Telegram source image download failed (HTTP " + response.status + ").");
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (!bytes.byteLength) throw new Error("Telegram source image is empty.");
  if (bytes.byteLength > MAX_PRIVATE_IMAGE_BYTES) throw new Error("Telegram source image exceeds the 15 MB private Drive image limit.");
  if (!detectImageMime(bytes)) throw new Error("Telegram source file is not a supported image (PNG, JPEG or WebP).");
  return bytes;
}
