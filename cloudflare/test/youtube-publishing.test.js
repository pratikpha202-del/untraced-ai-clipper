import test from "node:test";
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { encryptYoutubeToken, decryptYoutubeToken, createYoutubePublishAuthorizationUrl, createGoogleDriveAuthorizationUrl, deriveRenderUploadToken, isProductionApprovedLibraryImage, isReferenceEligibleLibraryImage, selectDriveLibraryImageForScene } from "../src/youtube_publishing.js";

function oauthEnv(statements) {
  return {
    GOOGLE_OAUTH_CLIENT_ID: "client-id",
    GOOGLE_OAUTH_CLIENT_SECRET: "client-secret",
    YOUTUBE_OAUTH_REDIRECT_URI: "https://worker.example/oauth/youtube/callback",
    DB: { prepare(sql) { return { bind(...values) { statements.push({ sql, values }); return { run: async () => ({ success: true }) }; } }; } }
  };
}
test("Google refresh tokens are encrypted at rest and can be decrypted", async () => {
  const env = { YOUTUBE_PUBLISH_TOKEN_ENCRYPTION_KEY: randomBytes(32).toString("base64") };
  const secret = { access_token: "access-secret", refresh_token: "refresh-secret", expires_at: 123456 };
  const ciphertext = await encryptYoutubeToken(env, secret);
  assert.equal(ciphertext.includes("refresh-secret"), false);
  assert.deepEqual(await decryptYoutubeToken(env, ciphertext), secret);
});
test("YouTube OAuth requests only the YouTube upload scope and stores a state hash", async () => {
  const statements = [];
  const url = new URL(await createYoutubePublishAuthorizationUrl(oauthEnv(statements), "12345"));
  assert.equal(url.searchParams.get("scope"), "https://www.googleapis.com/auth/youtube.upload");
  assert.equal(url.searchParams.get("access_type"), "offline");
  assert.equal(url.searchParams.get("prompt"), "consent");
  assert.equal(statements.length, 1);
  assert.match(statements[0].sql, /youtube_publish_oauth_states/);
  assert.notEqual(statements[0].values[0], url.searchParams.get("state"));
  assert.equal(statements[0].values[1], "12345");
});
test("Google Drive OAuth requests private file and read-only library scopes and stores a separate state hash", async () => {
  const statements = [];
  const url = new URL(await createGoogleDriveAuthorizationUrl(oauthEnv(statements), "12345"));
  assert.deepEqual(new Set(url.searchParams.get("scope").split(" ")), new Set(["https://www.googleapis.com/auth/drive.file", "https://www.googleapis.com/auth/drive.readonly"]));
  assert.equal(url.searchParams.get("access_type"), "offline");
  assert.equal(statements.length, 1);
  assert.match(statements[0].sql, /google_drive_oauth_states/);
  assert.notEqual(statements[0].values[0], url.searchParams.get("state"));
  assert.equal(statements[0].values[1], "12345");
});
test("master asset library excludes unreviewed, restricted and oversized images", () => {
  assert.equal(isProductionApprovedLibraryImage({ mimeType: "image/png", size: "1000", appProperties: { license_review: "LICENSE_FOUND_REVIEW", license_id: "CC0" } }), false);
  assert.equal(isProductionApprovedLibraryImage({ mimeType: "image/png", size: "1000", appProperties: { license_review: "APPROVED", license_id: "CC-BY-NC" } }), false);
  assert.equal(isProductionApprovedLibraryImage({ mimeType: "image/png", size: "7000000", appProperties: { license_review: "APPROVED", license_id: "CC0" } }), false);
  assert.equal(isProductionApprovedLibraryImage({ mimeType: "image/png", size: "1000", appProperties: { license_review: "APPROVED", license_id: "CC0" } }), true);
  assert.equal(isProductionApprovedLibraryImage({ mimeType: "image/png", size: "1000", appProperties: { license_review: "APPROVED", license_id: "CC-BY license text" } }), true);
  assert.equal(isProductionApprovedLibraryImage({ mimeType: "image/png", size: "1000", appProperties: { license_review: "APPROVED", license_id: "CC-BY-ND" } }), false);
});
test("master asset scene matcher selects a relevant approved asset once", () => {
  const assets = [
    { id: "mountain", name: "Himalayan mountain landscape", description: "misty peaks" },
    { id: "gurukul", name: "Ancient Indian gurukul courtyard", description: "students studying under a banyan tree" }
  ];
  const scene = { location: "ancient gurukul courtyard", image_prompt: "students studying under a banyan tree" };
  assert.equal(selectDriveLibraryImageForScene(assets, scene)?.id, "gurukul");
  assert.equal(selectDriveLibraryImageForScene(assets, scene, new Set(["gurukul"])), null);
});

test("render upload authentication derives from the existing Google OAuth secret", async () => {
  const token = await deriveRenderUploadToken({ GOOGLE_OAUTH_CLIENT_SECRET: "private-oauth-secret" });
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:private-oauth-secret"));
  const expected = [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  assert.equal(token, expected);
  assert.equal(await deriveRenderUploadToken({ RENDER_RUNNER_TOKEN: "previously-configured-v1-token", GOOGLE_OAUTH_CLIENT_SECRET: "private-oauth-secret" }), expected);
  assert.equal(await deriveRenderUploadToken({}), "");
  assert.equal(await deriveRenderUploadToken({ RENDER_RUNNER_TOKEN: "previously-exposed-v1-token" }), "");
});

test("reference library keeps review-pending assets available without marking them production approved", () => {
  const review = { mimeType: "image/jpeg", size: "1200", appProperties: { license_review: "LICENSE_FOUND_REVIEW", license_id: "CC0" } };
  const unknown = { mimeType: "image/png", size: "1200", appProperties: { license_review: "LICENSE_NOT_FOUND" } };
  assert.equal(isReferenceEligibleLibraryImage(review), true);
  assert.equal(isProductionApprovedLibraryImage(review), false);
  assert.equal(isReferenceEligibleLibraryImage(unknown), true);
  assert.equal(isProductionApprovedLibraryImage(unknown), false);
  assert.equal(isReferenceEligibleLibraryImage({ mimeType: "image/gif", size: "1200" }), false);
  assert.equal(isReferenceEligibleLibraryImage({ mimeType: "image/png", size: "7000000" }), false);
});
test("master asset scene matcher supports Marathi and Devanagari metadata", () => {
  const assets = [
    { id: "river", name: "नदीकाठचा प्राचीन आश्रम", description: "गुरुकुलातील विद्यार्थी वटवृक्षाखाली अभ्यास करत आहेत" },
    { id: "desert", name: "Rajasthan desert dunes", description: "sand landscape" }
  ];
  const scene = { location: "प्राचीन आश्रम", image_prompt: "गुरुकुलातील विद्यार्थी वटवृक्षाखाली अभ्यास" };
  assert.equal(selectDriveLibraryImageForScene(assets, scene)?.id, "river");
});
