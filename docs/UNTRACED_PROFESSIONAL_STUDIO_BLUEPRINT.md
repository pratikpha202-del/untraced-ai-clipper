# UNTRACED AI STUDIO — Professional Platform Blueprint

Status: architecture baseline; implementation and live deployment are not implied by this document.

## Product goal

Evolve the existing UNTRACED creator workspace into a reusable, project-based AI production platform. Preserve the current Streamlit application, Telegram creator bot, Cloudflare worker, Google Flow connector, rendering engine, existing projects, generated assets, and checkpoints. This is an additive modernization, not a destructive rewrite.

## Product workspaces

1. **Home / Dashboard** — recent projects, create project, job activity, failed tasks, provider health, storage usage, and resume actions.
2. **Project setup** — project type (YouTube long-form, Shorts, Reels, story/anime), title, language, aspect ratio, target duration, style preset, and output destinations.
3. **Script Studio** — brief-to-outline, script versions, scene breakdown, dialogue, narration text, approval checkpoints.
4. **Character & Style Studio** — character bible, reference assets, style guide, continuity locks, versioned approvals.
5. **Image Studio** — provider selection, per-scene generation/import, reference attachment, preview, regenerate, QC, retry, and asset history.
6. **Video Studio** — image-to-video/provider routing, motion settings, shot duration, transitions, and scene-level previews.
7. **Audio Studio** — TTS/voice selection, dialogue, music and sound effects, timing/alignment, and audio QC.
8. **Editor** — ordered timeline, scene trims, transitions, subtitles, title cards, logo/end card, audio mix, preview.
9. **Export & Publish** — validated 16:9, 9:16 and 1:1 outputs; codec/size presets; thumbnail and metadata; optional connected publishing.
10. **Settings / Integrations** — credentials status (never expose secrets), provider permissions, storage, connected accounts, quotas, and diagnostics.

## Workflow and reliability requirements

- Every job belongs to a durable project and has a stable job ID, stage, status, timestamps, attempt count, provider, and structured error.
- Use bounded queues and provider-specific concurrency/rate limits. Do not launch an unbounded batch of scene requests.
- Make scene generation idempotent: a retry must not overwrite a successful asset unless the user explicitly chooses replace.
- Persist checkpoints after each completed stage. Resume only pending/failed work; never reset completed scenes.
- Retry transient errors with capped exponential backoff and jitter. Do not automatically retry permanent errors, authentication failures, quota exhaustion, or invalid input without a clear recovery action.
- Separate provider adapters from workflow orchestration. A provider outage must not corrupt project state.
- Use explicit provider capability/availability checks. Google Flow automation remains a local signed-in desktop Chrome connector; do not represent it as a server-side public API.
- Persist artifacts in configured durable object storage. Treat ephemeral app filesystem storage as cache only.
- Add job leases/locks to prevent duplicate workers and stale-job recovery with observable audit events.
- Show live progress from persisted job state, not fabricated percentages. Include last-updated time and stale status.
- Preserve all existing project manifests and assets during migrations. Schema changes must be additive and migration-tested.
- Keep secrets out of logs, UI, Git, and error messages.

## Quality gates

- Script gate: required fields, scene count, language, continuity, and user approval where configured.
- Character/style gate: reference availability and continuity validation.
- Image gate: file integrity, dimensions, non-empty output, prompt/scene mapping, and visual review status.
- Video gate: playable clip, expected duration/aspect ratio, audio/video stream presence, and scene order.
- Audio gate: playable audio, duration/alignment checks, clipping/silence checks where supported.
- Final export gate: ffprobe validation, expected resolution/aspect ratio, subtitle track/burn-in policy, audio mix, and successful sample decode.
- Publish gate: explicit user authorization, connected account check, platform constraints, and final preview.

## Implementation sequence

### Phase 0 — Baseline and safety
- Inventory current UI sections, services, worker endpoints, job state, storage, provider adapters, and tests.
- Record current production branch/deployment relationship and backup strategy.
- Capture a non-destructive baseline for existing project manifests and asset paths.

### Phase 1 — Unified project/job contract
- Define versioned project, asset, stage, job, provider-health, and event schemas.
- Add migration/backward-compatibility tests.
- Add job status API and a single source of truth for progress.

### Phase 2 — Studio navigation and dashboard
- Refactor the current Streamlit navigation into the named workspaces while preserving existing screens and callbacks.
- Add project list, recent activity, stage progress, and resume/retry controls.
- Ensure mobile layout remains usable.

### Phase 3 — Reliable orchestration
- Wire bounded queues, leases, idempotency, retry classification, timeout handling, and stale-job recovery.
- Add structured diagnostics and operator-visible provider health.
- Ensure each stage can be resumed independently.

### Phase 4 — Media workspaces
- Integrate existing script, character, image, audio, video, subtitle, and rendering services through adapters.
- Add scene-level previews and approvals; preserve manual Flow import/connector path.
- Add editor timeline and export presets.

### Phase 5 — End-to-end validation and rollout
- Run unit, migration, integration, and contract tests.
- Run a small canary project with a few scenes before any full production batch.
- Validate actual generated files and final MP4 with ffprobe and sample playback.
- Roll out behind feature flags; retain rollback path.

## Acceptance criteria

- Existing projects and assets remain readable and unchanged by default.
- A new project can progress stage-by-stage with persisted checkpoints.
- A failed scene can be retried without redoing successful scenes.
- Dashboard reflects durable job state and clearly marks stale/failed tasks.
- Provider quota/authentication failures show actionable errors and do not loop retries.
- Final exports pass automated media validation.
- A small canary run is completed before enabling large batches.

## Known constraints to keep visible

- GitHub source access does not provide access to Streamlit Cloud runtime logs, Cloudflare production bindings/database contents, Google Flow browser session, or live project media unless separately connected.
- CI success does not prove third-party AI generation, actual rendering, or publishing works in production.
- Never claim a project is complete until the final artifact exists and passes validation.
