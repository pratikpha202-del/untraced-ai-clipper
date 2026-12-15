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


## Studio architecture migration (in progress)

UNTRACED is being organized into four distinct user-facing studios:

- **Story Studio:** original stories and YouTube long-form videos only. Default output profile is 16:9. Reels/Shorts are not part of the Story wizard.
- **Reels Studio:** independent short-form creation with three planned modes: Topic to Reel, Script to Reel, and Source Video to Reel. The existing `reel_swapper.yml` is only the Source Video repurposing path; it downloads an existing video and reframes it. It does not generate an original Reel from a topic or script.
- **News & Deep Studio:** separate commentary workflows. Deep remains script-only until a dedicated renderer is implemented and verified.
- **Asset Studio:** reusable, versioned characters, rigs, backgrounds, music and SFX. Shared assets must survive project cleanup.

### Target Reel workflow

Topic to Reel: topic -> AI short script -> user approval -> vertical 9:16 shot plan -> visuals/animation -> AI voice, captions and audio mix -> QC -> preview approval -> private Drive delivery.

Script to Reel: supplied script -> validation and short-form adaptation -> user approval -> same vertical production path.

Source Video to Reel: supplied video or supported source URL -> source inspection -> 9:16 repurposing -> QC -> preview approval. This remains separate from generated Reels.

A Reel must be written and storyboarded for vertical viewing; changing only the aspect ratio of a long Story script is not sufficient. A future Long Video to Highlights feature may create separately edited short derivatives, but it is not the default Story output.

### Migration principles

1. Protect production/main and preserve all existing Drive character/rig assets.
2. Add a central Project Registry and Job Queue with per-project/per-stage idempotency, leases, heartbeats and cancellation. Do not use one global lock to block unrelated projects unnecessarily.
3. Keep legacy DB tables and commands as compatibility adapters until migration tests pass.
4. Give every stage durable checkpoints, typed errors and bounded retries.
5. Separate technical QC from user approval; critical failures block delivery, recoverable failures retry only the affected stage.
6. Track immutable script, asset and render versions.
7. Deploy only after unit, integration, cancellation, cleanup and live Telegram smoke tests pass.

### Implemented Story/Reels separation

- Story setup creates YouTube Long stories only: `content_mode: story_long_form`, 16:9 output, no shared Shorts/Reels generation.
- Reels are a separate Studio with three paths: Topic → Reel, Script → Reel, and Source Video → Reel.
- Topic/Script modes create a short-form script in Marathi, Hindi or English for 15/30/60 seconds and require script approval before production.
- Approved generated Reels reuse the production agents with a 9:16-only output profile. They are delivered to private Drive and require final preview approval; no automatic social publishing or YouTube metadata step is used.
- Source-video repurposing remains separate and accepts its own language/duration settings.


### Central Project Registry and job ledger

- `studio_projects` mirrors Story, News/Deep and source-video Reel project status from the existing tables. The legacy project tables remain authoritative during migration.
- `studio_jobs` records idempotent stage jobs, attempts, worker leases, heartbeats, cancellation requests and terminal results.
- `studio_project_events` records the job lifecycle timeline.
- `/studio` and `/projects` show the unified project dashboard; `/queue` shows queued/running/cancellation-requested jobs.
- Story, News/Deep, source-video Reel repurposing and generated Reel renders register jobs in the shared ledger. Runner callbacks close those jobs.
- Cleanup and project cancellation request cancellation for matching queued/running jobs.

### Per-project locks

New code uses `studio_project_locks`, keyed by project ID. Story, News, Deep and Reels no longer block unrelated projects through one singleton lock. The old `studio_project_lock` table is retained for migration/rollback compatibility; migration `0027` copies its active row and existing active projects into independent locks.

### Output profile separation

- New Story projects require only the 16:9 YouTube Long output. Their metadata review and publish confirmation are limited to YouTube Long.
- Legacy Story projects without an output profile retain the previous 9:16 + 16:9 behavior while they are being migrated.
- Source-video Reels now ask for language and maximum duration before dispatch, and use the shared job ledger.
- Reels Studio offers three distinct entry modes: Topic → Reel (AI writes a short script), Script → Reel (AI adapts supplied text), and Source Video → Reel (repurposes a supplied video/Instagram URL).
- Topic/Script Reels create a reviewable short-form script project, then reuse the shared production agents with a required 9:16 output profile. They deliver to private Drive after final approval and do not enter YouTube metadata/publishing.
- All four CI workflows pass, including Cloudflare Worker tests, Studio/Python tests, Owned Animation Director tests, and the FFmpeg render-runner Docker/health checks. D1 migrations 0026/0027 and Cloudflare Image/Telegram Worker deployment completed successfully. A real Telegram-to-private-Drive sample generation still needs a final live acceptance run.
