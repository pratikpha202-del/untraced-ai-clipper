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

After script approval, the Telegram worker creates a locked character bible, visual style guide, scene prompts and narration audio. The currently wired Image Worker still uses Cloudflare Workers AI FLUX models; its daily free-generation cap and provider quota can pause work, and there is no paid fallback. **Important QC status:** the independent Image Quality Worker is wired into the Telegram image-review path and is designed to fail closed when its reviewer or validated response is unavailable. Structural checks alone do not prove character identity, anatomy, anime style or scene accuracy; a live generated frame passing visual review is not yet proven. The authenticated ComfyUI scene queue is merged into the mainline through PR #260 and is wired into the Telegram Image Agent behind the optional `COMFYUI_WORKER_TOKEN` secret. It becomes usable only after the token is installed and the Colab helper is running with a compatible model and tested API workflow. Until then, Telegram may continue using its existing free FLUX route, subject to provider quota. Do not describe any generated frame as visually QC-approved until the independent supervisor returns a validated PASS. Do not describe any generated frame as visually QC-approved until the independent supervisor returns a validated PASS. Generated image assets are never sent to Telegram; approved private Drive checkpoints are used by the renderer. FLUX storyboard outputs are source keyframes, not final video frames.

## ComfyUI scene-image queue

The optional production ComfyUI backend uses an outbound Colab GPU worker and a
Cloudflare D1 queue. Colab does not expose port 8188 or create a public tunnel:
the notebook calls the authenticated Cloudflare Worker, fetches only the
project's allow-listed private character references, runs the local ComfyUI API,
and posts JPEG keyframes back. Cloudflare stores each frame in the owner's
private Drive and resumes the same Telegram Image Agent; the independent visual
QC gate must pass before rendering.

To enable this backend, add a high-entropy `UNTRACED_COMFYUI_WORKER_TOKEN`
GitHub Actions secret. The deployment workflow installs it as the Cloudflare
`COMFYUI_WORKER_TOKEN` secret and applies migration 0014. Put the same token
in the Colab helper's secret manager as `UNTRACED_COMFYUI_WORKER_TOKEN`.
The notebook runtime also needs `UNTRACED_QUEUE_URL` set to
`https://untraced-telegram-control.pratikpha202.workers.dev`,
`COMFYUI_URL=http://127.0.0.1:8188`, and `COMFYUI_API_WORKFLOW` pointing
to an exported ComfyUI API-format workflow JSON. Keep ComfyUI bound to loopback;
never expose port 8188 publicly. Run
`python services/comfyui_queue_worker.py` after ComfyUI is healthy.
If the token is absent, the Telegram Image Agent retains its existing free
Workers AI provider path; it never silently treats the GPU queue as active.

GPU worker status is separate from visual QC: uploaded frames are
`generated_unreviewed` and cannot be used for rendering until the Telegram
Image Quality Supervisor reviews them.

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

Scene generation is not yet a completed visual-QC stage, and local ComfyUI is not yet wired into the Telegram production path. Owned 2D animation, universal scene-to-animation handoff, independent temporal MP4 QC, final-video approval and end-to-end publishing must all be verified separately; never treat a scene keyframe as a completed video.

## Local checks

```sh
cd cloudflare
npm test
```
