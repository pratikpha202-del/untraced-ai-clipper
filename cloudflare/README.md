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

After script approval, the Telegram worker creates a locked character bible, visual style guide, scene prompts and narration audio. The Image Agent now generates environment backgrounds only with FLUX.2 Klein 4B in portrait 576×1024; it does not receive character PNGs, reference sheets or rig parts. Verified same-owner private rig packs are reused at render time, while incomplete packs remain a separate prerequisite. The free-generation cap can pause work, and there is no paid fallback. **Important QC status:** the independent Image Quality Worker is wired into the Telegram image-review path and is designed to fail closed when its reviewer or validated response is unavailable. Structural checks alone do not prove character identity, anatomy, anime style or scene accuracy; a live generated frame passing visual review is not yet proven. The legacy GPU queue has been removed from the production request path; production image generation uses the configured Workers AI image worker, while video rendering remains on the owned CPU/FFmpeg runner. Generated image assets are never sent to Telegram; approved private Drive checkpoints are used by the renderer. FLUX storyboard outputs are source keyframes, not final video frames.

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
- Script approval generates the character bible, script-based scene prompts and narration audio. Image generation remains provider-limited; scene visual QC is fail-closed until an independent reviewer is configured.

Scene generation and final video still require live end-to-end acceptance; the supported production path is CPU rendering with hosted image generation and visual review. Owned 2D animation, universal scene-to-animation handoff, independent temporal MP4 QC, final-video approval and end-to-end publishing must all be verified separately; never treat a scene keyframe as a completed video.

## Local checks

```sh
cd cloudflare
npm test
```

## Separate YouTube and Reels workflows

- Story projects are the YouTube production path: the Story wizard's vertical output count refers to YouTube Shorts only; it does not create Instagram/Facebook Reels.
- Source-video repurposing is a separate Reel project path started with `/reels`. It collects a source video or Instagram URL, then language and output duration, and creates a separate `reel_projects` record and GitHub Actions job.
- Reel workflow inputs support `auto`, `mr`, `hi`, `en` and 15/30/60-second output choices. The source audio is retained by the repurposing renderer.
- Story publishing and Reel preview/approval are independent; a Story project's YouTube output does not automatically create or publish Instagram/Facebook Reels.
