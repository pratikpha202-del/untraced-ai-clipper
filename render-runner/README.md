# UNTRACED Self-hosted Render Runner

A Docker service that renders UNTRACED projects locally with FFmpeg. It supports both the legacy still-image renderer and the owned rig-based 2D animation engine. No paid video-generation service is called.

## Required environment

- `RENDER_RUNNER_TOKEN`: long random shared secret used in the `Authorization` header.
- `TELEGRAM_BOT_TOKEN`: existing Telegram bot token, used only to download project assets and deliver the rendered MP4.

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

Authenticated `POST /render` accepts `project`, `chat_id`, `callback_ref` and `aspect` (`16:9`, `9:16` or `4:5`). The project must contain `voice.file_id`.

### Owned 2D animation mode

Pass both additional fields:

- `animation_project`: complete renderer JSON with `characters`, rigged `scenes`, motion tracks, camera and effects.
- `animation_assets`: object mapping every relative asset path referenced by the animation project to a Telegram `file_id`. This includes background images and every transparent character-rig layer/state image.

The runner validates asset paths, downloads the supplied parts into an isolated temporary project, calls `untraced_2d_engine.render_project`, encodes the animated frames with FFmpeg and muxes the saved narration. The response explicitly reports `render_mode: owned_2d_animation`. If the 2D project or its asset map is incomplete, rendering fails; it does not silently fall back to a still-image slideshow.

Example shape (IDs are placeholders, not usable file IDs):

```json
{
  "project": {"project_id": "story-id", "topic": "Story", "voice": {"file_id": "VOICE_FILE_ID"}},
  "chat_id": 123456,
  "callback_ref": "abcd1234",
  "aspect": "9:16",
  "animation_project": {
    "title": "Story",
    "fps": 24,
    "aspect_ratio": "9:16",
    "characters": {},
    "scenes": []
  },
  "animation_assets": {
    "backgrounds/train-platform.png": "BACKGROUND_FILE_ID",
    "characters/hero/head.png": "HEAD_LAYER_FILE_ID"
  }
}
```

The example scene/character arrays above are intentionally abbreviated; supply a complete valid engine project and all referenced assets.

### Legacy slideshow mode

When neither animation field is supplied, the runner keeps the existing `production.scenes[].image_file_id` path and returns `render_mode: legacy_slideshow`. This compatibility mode is not an animated 2D output and must not be represented as one.

## Deployment boundary

This change wires the owned renderer into the container and adds a strict 2D render contract. It does not yet make the story-generation stage create transparent, separated character rigs or automatically send `animation_project` plus `animation_assets` to the runner. The current Telegram image stage still produces scene images, not animation-ready character anatomy. A real story can use this mode only after those rig layers and the complete animation project have been created and passed visual review.

The Worker dispatch, private Drive storage, final approval and social publishing paths remain separate integrations. Deploying this container alone does not create a VM or activate the service.
