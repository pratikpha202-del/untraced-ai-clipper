# UNTRACED AI Content Studio

A Streamlit-based creator workflow for long-form YouTube videos and vertical Shorts/Reels.

## Current capabilities

- Topic-based project creation and a 70-scene Google Flow prompt manifest.
- Gemini 3.8 Flash script generation for 7–10 minute narration.
- Gemini 3.8 Flash TTS narration with selectable voice and direction.
- Local Google Flow connector: generates images through the user's own Chrome session, downloads them, and uploads images plus a status manifest to R2. The Studio can sync the cloud assets for rendering.
- FFmpeg long-form MP4 rendering in 16:9.
- Optional royalty-free/licensed background music mix.
- Whisper SRT subtitle generation; subtitles can be embedded as a selectable subtitle track.
- Transcript-guided highlight selection for vertical 9:16 Shorts/Reels. Whisper provides timestamps and Gemini ranks candidate moments when the API key is available; heuristic ranking is the fallback.
- YouTube/Instagram publishing pack: title options, description, hashtags, thumbnail prompt, pinned comment.
- Existing YouTube download and manual Reels workflows remain available.
- Optional Redis/RQ background worker and Cloudflare R2 / S3-compatible artifact storage for persistent script, voice, render and Shorts jobs.

## Quick start

1. Install Python 3.11+ and FFmpeg (including ffprobe).
2. Install dependencies: `pip install -r requirements.txt`.
3. Set `GOOGLE_API_KEY` in Streamlit Secrets or the environment.
4. Run `streamlit run main.py`.

## Streamlit Cloud Secrets

Minimum for Gemini features:

```toml
GOOGLE_API_KEY = "your-google-ai-studio-api-key"
```

Optional background worker and durable storage:

```toml
REDIS_URL = "rediss://..."
R2_ENDPOINT_URL = "https://<account-id>.r2.cloudflarestorage.com"
R2_BUCKET = "your-bucket"
R2_ACCESS_KEY_ID = "..."
R2_SECRET_ACCESS_KEY = "..."
```

Never commit real secrets. See [background worker deployment](docs/BACKGROUND_WORKER_DEPLOYMENT.md).

## Google Flow image workflow

This project intentionally uses Google Flow for images. The app creates prompts and accepts Flow-exported images; it does not claim to automate the Flow website or use an undocumented Flow API.

## YouTube HTTP 403

The downloader now tries the `web_safari` client first and can use the BGUTIL provider with `mweb` when `BGUTIL_BASE_URL` is configured. A provider service must actually be running and reachable. Even a valid PO token cannot guarantee downloads if YouTube blocks the hosting egress IP. See [403 diagnosis](docs/YOUTUBE_403_DIAGNOSIS.md).

## Important limitations

- Google Flow images still require manual export/import.
- Vertical clips are transcript-guided draft highlights, not guaranteed viral selections or subject-tracked crops; framing currently uses a centered 9:16 crop.
- Streamlit Cloud local files are ephemeral. Use Redis + R2 and a separate worker for durable long-running script, voice, render and Shorts jobs.
- Live Gemini API generation, a full media render, and an actual YouTube download from the deployed Streamlit runtime require the user's configured API key, Flow assets, and deployment environment; CI does not test those external services.
