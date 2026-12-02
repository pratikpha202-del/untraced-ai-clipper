# UNTRACED Self-hosted Render Runner

A small Docker service that renders project scene images + narration into MP4 using the repository's FFmpeg renderer. It does not call a paid video-generation service.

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

The runner downloads media from Telegram, calls `services.video_renderer.render_slideshow`, then sends the MP4 back to the same Telegram chat with final-video Approve / Reject buttons. The Worker-side dispatch, callback handling, and persistence integration are a separate required step; deploying this container alone does not activate automatic production.

## Security

Keep the runner behind HTTPS/reverse proxy and firewall it to the Worker where possible. Never commit either secret. Do not expose port 8080 directly to the public internet without TLS and a strong token.
