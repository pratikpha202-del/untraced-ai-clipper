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
