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

After script approval, the Telegram worker automatically creates a locked character bible, visual style guide, recurring locations, and a dynamic number of scene prompts based on the approved script. It then generates narration with Gemini TTS and sends the WAV to Telegram, followed by a Google Flow manifest with scene timings weighted to narration length. Audio is delivered to Telegram rather than persisted in R2. The existing Google Drive OAuth implementation remains tied to the active Streamlit session and is not reused by this Worker.

## Required GitHub repository secrets

- `CLOUDFLARE_ACCOUNT_ID`
- `CLOUDFLARE_API_TOKEN` — account-scoped token with Workers Admin and D1 Write
  permissions (needed to create the Worker and D1 database; Workers Admin also
  permits reading/creating the workers.dev subdomain)
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_ALLOWED_USER_IDS`
- `GOOGLE_API_KEY` — optional Gemini key (same Google AI Studio key used by Streamlit)
- `GROQ_API_KEY` — optional Groq key; add this as a GitHub Actions secret to enable the backup provider

At least one of `GOOGLE_API_KEY` or `GROQ_API_KEY` is required. Both are free-tier providers, but each has its own rate and usage limits. The router observes Retry-After/reset hints where available, persists cooldown state in D1, skips cooling providers, and automatically tries them again after cooldown. No paid API is configured or called.

The two Telegram secrets were already created for the first Python worker.
Do not place any secret in source code or commit it.

## Deploy

1. Add the Cloudflare account ID, Cloudflare API token, and Google API key as
   GitHub Actions secrets. Existing Telegram secrets are reused.
2. The deployment workflow automatically creates/reuses the D1 database,
   applies its schema, deploys the Worker and Workflow, installs runtime
   secrets, creates a free workers.dev subdomain if needed, and registers
   Telegram's webhook.
3. Verify the public health endpoint `/health` and send `/start` to the bot.

## Bot commands

- `/start`, `/help`
- `/story topic | English | 8`
- `/script topic | Marathi | 10`
- Plain text topic messages
- `/status`
- Inline Approve / Regenerate / Reject
- Script approval — automatically generates the character bible and script-based scene prompts, then narration audio and a timed Google Flow manifest. No separate `/produce` or `/voice` command is required.

The automatic Cloudflare stages end with a downloadable Google Flow manifest and narration WAV. Actual Google Flow image generation still requires the signed-in desktop Chrome session. The Python Studio can then render a video, create vertical Shorts/Reels, and publish to connected YouTube/Instagram accounts when the required OAuth and private R2 settings are configured. Facebook suspense teaser generation remains a separate workflow.

## Local checks

```sh
cd cloudflare
npm test
```
