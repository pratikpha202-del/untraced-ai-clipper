# UNTRACED Telegram Control — Cloudflare Free

This is the webhook-based Telegram runtime for the existing UNTRACED Studio.
It is separate from the Streamlit process and does not replace or delete the
existing Python bot.

## Free-plan architecture

- Cloudflare Workers Free receives Telegram HTTPS webhooks.
- Cloudflare Workflows runs script generation durably, including long Gemini API
  network waits.
- Cloudflare D1 stores project manifests, narration text, callback references,
  and each user's latest-project pointer.
- A free-provider router tries Gemini first and Groq second (configurable order); quota/rate-limit failures trigger automatic fallback.
- Provider cooldowns are persisted in D1 and providers become eligible again after their cooldown expires.
- Gemini Developer API and Groq API generate narration; configure either key or both.
- Telegram receives the script and Approve / Regenerate / Reject controls.

After script approval, the Telegram worker automatically creates a locked character bible, visual style guide, recurring locations, dynamic scene prompts, and narration audio. The dedicated Image Worker uses Cloudflare Workers AI FLUX.1 schnell to generate scene images. Every generated image is reviewed by the Gemini-vision Image Quality Supervisor for character identity, colour, scene accuracy and anatomy; failed reviews trigger targeted regeneration, with a bounded three-attempt limit and manual-review escalation. Only QC-passed images are uploaded to the user's private `UNTRACED_PRIVATE_STORAGE` Google Drive folder. Generated images are never sent to Telegram. Rendering retrieves scene images through an authenticated Worker endpoint; legacy Telegram-only images are considered unreviewed and must be regenerated/migrated before rendering. Image generation has a hard safety cap of 100 actual generations per UTC day (including correction attempts); there is no paid image-provider fallback. The daily cap is tracked in D1, and paused projects automatically resume after the next daily reset. FLUX.1 schnell produces 512x512 storyboard assets rather than final 16:9 video frames. Narration audio continues to use its existing saved attachment flow.

## Required GitHub repository secrets

- `CLOUDFLARE_ACCOUNT_ID`
- `CLOUDFLARE_API_TOKEN` — account-scoped token with Workers Admin and D1 Write
  permissions (needed to create the Worker and D1 database; Workers Admin also
  permits reading/creating the workers.dev subdomain)
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_ALLOWED_USER_IDS`
- `GOOGLE_API_KEY` — optional Gemini key (same Google AI Studio key used by Streamlit)
- `GROQ_API_KEY` — optional Groq key; add this as a GitHub Actions secret to enable the backup provider
- `GITHUB_ACTIONS_TOKEN` — optional fine-grained GitHub token for immediate render dispatch; grant this repository **Actions: Read and write** and **Contents: Read**. Without it, the scheduled free D1 render queue handles MP4 rendering automatically; no PAT is required.

At least one of `GOOGLE_API_KEY` or `GROQ_API_KEY` is required. Both are free-tier providers, but each has its own rate and usage limits. The router observes Retry-After/reset hints where available, persists cooldown state in D1, skips cooling providers, and automatically tries them again after cooldown. No paid API is configured or called.

The two Telegram secrets were already created for the first Python worker.
Do not place any secret in source code or commit it.

## Deploy

1. Add the Cloudflare account ID, Cloudflare API token, and Google API key as
   GitHub Actions secrets. Existing Telegram secrets are reused. Add
   `GITHUB_ACTIONS_TOKEN` to enable free cloud MP4 rendering; without it,
   automatic image generation can still complete but render dispatch will fail.
2. The deployment workflow automatically creates/reuses the D1 database,
   applies its schema, deploys the Worker and Workflow, installs runtime
   secrets, creates a free workers.dev subdomain if needed, and registers
   Telegram's webhook.
3. Verify the public health endpoint `/health` and send `/start` to the bot.

## Bot commands

- `/start`, `/help`, `/demo` (runs the offline 2D demo and sends its MP4 directly to the requesting Telegram chat)
- `/story topic | English | 8`
- `/script topic | Marathi | 10`
- Plain text topic messages
- `/status`
- Inline Approve / Regenerate / Reject
- Script approval — automatically generates the character bible, script-based scene prompts, narration audio, and free FLUX scene images. No separate `/produce`, `/voice`, or desktop Google Flow step is required.

The automatic Cloudflare stages now generate and deliver scene images without requiring desktop Google Flow. Cloud MP4 rendering, a Telegram final-video approval gate, and end-to-end YouTube/Instagram publishing are still unfinished integrations; do not treat image delivery as a completed video. Facebook suspense teaser generation remains a separate workflow.

## Local checks

```sh
cd cloudflare
npm test
```
