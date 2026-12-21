# UNTRACED CPU Reels Studio

The CPU Reels Studio is integrated into the existing Telegram Reels handler. It runs on GitHub-hosted CPU runners and uses the already-connected private Google Drive. It does not use a GPU, Cloudflare R2, a service-account key, or a paid video-rendering API.

## Private Google Drive folders

The first Reels Studio job creates this structure inside the existing UNTRACED_PRIVATE_STORAGE folder:

\`\`\`text
UNTRACED_PRIVATE_STORAGE/
└── Reels_Studio/
    ├── raw_videos/       # MP4/MOV source clips
    ├── style_reference/  # reference reels + style_sheet.json
    └── export/           # final 1080x1920 MP4 files
\`\`\`

Add source clips to raw_videos and one or more reference reels to style_reference from the Google Drive iPhone app. Source assets are read only; the renderer does not delete them.

## Telegram commands

- /reels — opens the existing Reels menu. Choose Analyze Style.
- /analyze_style — analyze style_reference and save style_sheet.json.
- /make_reel mr --duration 15 --brand untraced <script> — Marathi 15-second test.
- /make_reel hi <script> — Hindi voice and captions.
- /make_reel en <script> — English voice and captions.
- Attach an audio file and use caption /make_reel mr to use that recording as narration.

Duration values: 15, 30, 45, 60. Branding values: off, untraced, pratik_untraced. Branding defaults to off. A supplied script is narrated as written; for topic-to-script generation, the existing Topic → Reel flow remains available.

The bot sends an MP4 preview with Approve Reel and Reject Reel buttons. Approval records the review decision; it does not automatically publish to social platforms.

## Existing secrets

No new GitHub secret is required when the existing deployment secrets are present:

- TELEGRAM_BOT_TOKEN — existing Telegram bot token in GitHub Actions.
- GOOGLE_OAUTH_CLIENT_SECRET — existing Google OAuth client secret in GitHub Actions and the Cloudflare Worker; used to derive the Worker upload credential.
- RENDER_RUNNER_URL — optional existing Worker URL; defaults to the deployed UNTRACED Telegram Control Worker.

The Worker already uses GITHUB_ACTIONS_TOKEN (provisioned from the existing UNTRACED_ACTIONS_TOKEN deployment secret) to dispatch GitHub workflows. The Worker issues a short-lived Google Drive access token to the workflow after validating the shared credential and Telegram user ID. The refresh token remains encrypted in D1 and is never sent to GitHub Actions.

## iPhone test checklist

1. Open Google Drive on iPhone and add one short reference reel to Reels_Studio/style_reference and one or two source clips to Reels_Studio/raw_videos. The folders are created by the first bot job if they do not exist yet.
2. In Telegram, send /reels and tap Analyze Style (or send /analyze_style). Confirm the bot reports cut interval, motion/zoom estimate, caption region, audio energy, and the saved style_sheet.json.
3. Send a short Marathi test script with /make_reel mr --duration 15 --brand untraced <script>. Aim for roughly 25–35 spoken words. For audio input, attach a short audio file and caption it /make_reel mr.
4. Wait for the GitHub Actions run to finish. The bot should return a 9:16 MP4 preview; confirm it is also in Reels_Studio/export.
5. Tap Reject Reel for a test you do not want to keep, or Approve Reel to record approval. This approval alone does not trigger social publishing.

## Rendering details and limitations

- FFmpeg + OpenCV + NumPy + Pillow render at 1080x1920, 24 fps, with cut pacing derived from the style sheet, animated crop/zoom/pan, a restrained cinematic grade, captions, and optional bottom-center branding.
- Edge TTS supplies Marathi/Hindi/English neural voices. If it is unavailable, eSpeak is used as a local fallback; Marathi pronunciation may be less natural.
- Faster-Whisper runs on CPU (tiny, int8) for word timings. If transcription is unavailable, phrase-level subtitle timing is estimated from the script.
- Caption-region and motion/zoom analysis are computer-vision estimates, not semantic OCR or exact camera-motion reconstruction. style_sheet.json can be edited manually.
- Telegram Bot API download/send size limits apply. The workflow refuses a final MP4 larger than 49 MB.
- GitHub Actions minutes and Google Drive storage remain subject to existing plan/quotas. No paid rendering service is called.
