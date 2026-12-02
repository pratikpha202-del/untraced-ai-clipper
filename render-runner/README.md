# UNTRACED Self-hosted Render Runner

A Docker service that renders project scene images + narration into MP4 using the repository's FFmpeg renderer. It does not call a paid video-generation service.

## Required environment

- `RENDER_RUNNER_TOKEN`: long random shared secret used in the `Authorization` header.
- `TELEGRAM_BOT_TOKEN`: the existing Telegram bot token, used only to download stored scene/audio files and send the final MP4.

## Run

```bash
docker build -f render-runner/Dockerfile -t untraced-render-runner .
docker run -d --restart unless-stopped -p 8080:8080 \
  -e RENDER_RUNNER_TOKEN='replace-with-a-long-random-secret' \
  -e TELEGRAM_BOT_TOKEN='your-existing-bot-token' \
  --name untraced-render-runner untraced-render-runner
```

Health check: `GET /health`.

## Render contract

Authenticated `POST /render` accepts JSON containing:

- `project`: project JSON with `project_id`, `topic`, `production.scenes[].image_file_id`, and `voice.file_id`.
- `chat_id`: Telegram chat that owns the project.
- `callback_ref`: existing short project callback reference.
- `aspect`: `16:9` or `9:16`.

The runner downloads media from Telegram, calls `services.video_renderer.render_slideshow`, then sends the MP4 back to the same Telegram chat with final-video Approve / Reject buttons. The Worker dispatches completed image projects to the runner automatically when `RENDER_RUNNER_URL` and `RENDER_RUNNER_TOKEN` are configured.

## One-time hosting setup

Deploy this container on an always-on Linux VM with Docker and a stable HTTPS URL. Set the same long random token as `RENDER_RUNNER_TOKEN` on the VM and as the GitHub Actions secret. Set the public HTTPS base URL as the `RENDER_RUNNER_URL` GitHub Actions secret. Re-run the Cloudflare deployment workflow so the Worker receives both secrets.

Keep the runner behind HTTPS/reverse proxy and firewall it to the Worker where possible. Never commit either secret. Do not expose port 8080 directly to the public internet without TLS and a strong token.

## Current boundary

The runner can render and deliver the final MP4 and the Worker records final Approve / Reject decisions. The actual YouTube/Instagram publishing integration and automatic revision/re-render loop are still separate unfinished work. Deploying this container alone does not create a VM or activate it.
