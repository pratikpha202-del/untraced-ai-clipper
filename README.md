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
- Instagram Reels publishing through Meta's Graph API for configured professional accounts; requires a public video URL. See [Instagram Reels publishing setup](docs/INSTAGRAM_REELS_PUBLISHING.md).
- Existing YouTube download and manual Reels workflows remain available.
- Optional Redis/RQ background worker and Cloudflare R2 / S3-compatible artifact storage for persistent script, voice, render and Shorts jobs.
- Reusable hybrid 2D anime production routing: explicitly selected single-character dialogue close-ups can use the optional ComfyUI audio-driven talking-scene provider, while action/wide/multi-character scenes stay on the local rig renderer; clips are normalized and assembled into one episode. See [hybrid talking-scene routing](docs/COMFYUI_AUDIO_DRIVEN_TALKING_SCENES.md).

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

The repository includes a **local desktop connector** (`tools/flow_connector.py`) that drives the user's own signed-in Google Chrome through the unofficial `@swissmarley/gflow-cli` project. It is not a Google API and does not bypass login, CAPTCHA, quotas, or account restrictions.

Requirements: Node.js 20+, desktop Google Chrome, a Google account with Flow access, and configured R2 credentials on the desktop. Install and authenticate once:

```bash
npm install -g @swissmarley/gflow-cli
gflow auth login
gflow doctor
```

Keep the local Chrome profile available. Download the Studio project's `project.json`, then run:

```bash
python tools/flow_connector.py /path/to/project.json --profile default
```

For Telegram-created stories, send `/flowpack` to the private UNTRACED bot after `/produce`; it returns a Flow-ready JSON manifest with the character bible and scene-to-character IDs. Download that file to the desktop before running the connector.\n\nThe connector checks `gflow doctor` before generating, processes pending scenes, downloads generated images, uploads them to the project's R2 folder, and uploads a completion manifest. Streamlit Cloud cannot control the user's local Chrome session; run this connector on a desktop computer. iPhone Chrome alone cannot host local Node/Chrome automation.

## Free 2D / anime image alternatives\n\n- **Google Flow (primary):** browser-based, reference-aware generation and saved Characters. Its free image quotas are model-specific and can change; check the current model selector and account limits before a large batch.\n- **Tensor.Art / SeaArt (manual alternatives):** browser-based anime model libraries with free daily credits and reference/LoRA features. Free allowances and model rights vary, so check each model's license and current account balance before using images in monetized videos.\n- **PixAI (manual fallback):** anime-focused web generator with daily free credits and reference/LoRA workflows on the site. Its public API is a separate authenticated service; API creation requires an API key and account/API access, so the free website allowance must not be assumed to be free API quota. No PixAI API key is required for the current Flow connector.\n- **ComfyUI + Anima + Anima Ref Adapter (local fallback):** open anime illustration model with reference-image character consistency. It runs locally and does not charge per image, but needs a capable computer/GPU, substantial model downloads, and the Anima model license is non-commercial.\n\nUNTRACED currently automates Google Flow through the local desktop connector. PixAI is a manual alternative and ComfyUI is a separate local setup; neither is silently used as an automatic fallback, and no image is generated without a clear provider choice.\n\n## Reel Swapper character reference (PR #403)

- The private Telegram command `/setcharacter` accepts an image captioned with the command, or a reply to an image with `/setcharacter`.
- The new avatar is stored under the separate character ID `CHAR_PRATIK`; legacy `CHAR_01` is not modified or used as the new avatar.
- Reference upload is private Google Drive storage. Do not upload portrait photos to GitHub or public repositories.
- A later source video is submitted with `/swap dress=default lang=mr`; the source video is a motion/video input, while the saved portrait is the character identity reference.
- The command and pipeline are not live until PR #403 is merged and the Worker/workflow are deployed. A saved portrait is only a reference checkpoint; 16-part rig generation and real-video render still require separate tests.

## YouTube HTTP 403

The downloader now tries the `web_safari` client first and can use the BGUTIL provider with `mweb` when `BGUTIL_BASE_URL` is configured. A provider service must actually be running and reachable. Even a valid PO token cannot guarantee downloads if YouTube blocks the hosting egress IP. See [403 diagnosis](docs/YOUTUBE_403_DIAGNOSIS.md).

## Important limitations

- Google Flow automation requires the local desktop connector and a signed-in Chrome profile; it is not executed inside the Streamlit Cloud process.
- Vertical clips are transcript-guided draft highlights, not guaranteed viral selections or subject-tracked crops; framing currently uses a centered 9:16 crop.
- Streamlit Cloud local files are ephemeral. Use Redis + R2 and a separate worker for durable long-running script, voice, render and Shorts jobs.
- Live Gemini API generation, a full media render, and an actual YouTube download from the deployed Streamlit runtime require the user's configured API key, Flow assets, and deployment environment; CI does not test those external services.

## Optional ComfyUI API animation backend

A local ComfyUI API provider is available for pose-driven AI video workflows. It uses a user-exported API-format workflow, configured node IDs, a local ComfyUI input directory, and FFmpeg H.264 encoding. It is an optional backend; the existing local 2D renderer remains available. Setup, workflow requirements, limitations and verification boundaries are documented in [ComfyUI animation backend](docs/COMFYUI_ANIMATION_BACKEND.md). The adapter polls the ComfyUI history API and does not require a WebSocket client package.


## Optional audio-driven talking scenes

UNTRACED also includes an optional ComfyUI talking-scene adapter. It takes a character reference image plus a generated dialogue audio file, stages both in the ComfyUI input directory, and runs a configured EchoMimic/SadTalker-style API workflow. See [the setup and limitations guide](docs/COMFYUI_AUDIO_DRIVEN_TALKING_SCENES.md). The adapter does not assume `/upload/image` accepts audio; it requires a shared ComfyUI input directory. Actual anime-face lip-sync quality must be verified with a local GPU render.
