# UNTRACED free GitHub Actions rendering

This mode uses a fresh GitHub-hosted Ubuntu runner only when a script has completed scene-image generation. It does not require an always-on VM or a paid video-rendering service.

## Cost condition

The repository must remain **public** and the workflow must use the standard `ubuntu-latest` runner. GitHub documents standard hosted runner usage in public repositories as free. Private repositories have included quotas and may incur charges beyond them. See https://docs.github.com/en/actions/concepts/billing-and-usage.

## One-time secrets

1. In the repository, open **Settings → Secrets and variables → Actions → New repository secret**.
2. Add `TELEGRAM_BOT_TOKEN` with the existing bot token. Do not paste it into source code, issues, chat, or workflow inputs.
3. Create a fine-grained GitHub personal access token restricted to this repository, with **Actions: Read and write** permission. The workflow-dispatch API requires Actions: write: https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event
4. In Cloudflare Worker secrets, add that token as `GITHUB_ACTIONS_TOKEN`. Do not add it to normal variables.
5. Optional Worker variable: `GITHUB_REPOSITORY=pratikpha202-del/untraced-ai-clipper`.

## Workflow

Cloudflare dispatches `.github/workflows/untraced-free-render.yml` after all scene images and narration are ready. The job downloads Telegram media, renders with FFmpeg, compresses to 720p H.264/AAC and sends the MP4 back to the same Telegram chat with final Approve / Reject buttons.

The job rejects outputs above 49 MB because the Telegram cloud Bot API upload limit is 50 MB. Long or complex videos may need a lower bitrate or another delivery route.

## Security and limitations

- The Telegram bot token is stored only as a GitHub Actions secret.
- The GitHub token is stored only as a Cloudflare Worker secret and should be limited to Actions: write on this repository.
- The render payload contains Telegram file IDs and project metadata; it does not contain the bot token.
- This is a slideshow renderer using generated scene stills and narration, not full-motion animation.
- The existing Docker runner is retained as a fallback; this workflow does not delete or replace it.
- YouTube and Instagram auto-publishing are not enabled by this rendering change. Final video approval remains a separate step.


## Immediate event-driven rendering from the Cloudflare Worker

The Telegram Worker can start the dedicated `untraced-free-render.yml` workflow immediately with GitHub's `workflow_dispatch` API. Configure the Worker secret `GITHUB_ACTIONS_TOKEN` with a fine-grained GitHub personal access token scoped to this repository and **Actions: write** permission. Keep the token in Cloudflare Worker secrets only; never commit it to the repository or send it through Telegram.

Add it as a GitHub repository Actions secret:

1. Open repository **Settings → Secrets and variables → Actions**.
2. Select **New repository secret**.
3. Name it `GITHUB_ACTIONS_TOKEN`.
4. Paste a fine-grained token limited to this repository with **Actions: write** permission.

The existing Cloudflare deployment workflow automatically copies this repository secret into the Worker as a Cloudflare secret on the next deployment. Never paste the token into Telegram, source code or a chat. The Worker will then dispatch the render workflow as soon as the Production Pack, images and Image QC gate are ready. The five-minute schedule has been removed. The D1 queue workflow remains manual-only for recovery; normal production rendering is event-dispatched by the Master Agent. If the secret is absent, `/status` reports a render blocker rather than waiting silently. Render completion/failure callbacks are sent to the Worker and routed to the Master Agent.

## Private scene image storage and QC

New scene images are reviewed with the Gemini vision model before acceptance, then uploaded into the private `UNTRACED_PRIVATE_STORAGE` Drive folder. Failed reviews trigger up to two targeted regenerations (three attempts total). Rendering downloads scene images from Drive through the authenticated Worker endpoint. The D1 render queue refuses projects unless every scene has a private Drive asset and a passed QC result. Legacy Telegram-only scene images are treated as unreviewed and are regenerated/migrated when `/produce` resumes.
