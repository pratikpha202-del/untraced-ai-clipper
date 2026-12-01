# UNTRACED AI Content Studio — implementation notes

## Current foundation (branch: studio-foundation)

- `services/studio_project.py`: creates a topic project, JSON manifest, named scene prompts, and a Google Flow import guide.
- `services/gemini_tts.py`: optional Gemini 3.8 Flash TTS integration. Reads `GOOGLE_API_KEY` (or `GEMINI_API_KEY`) from deployment secrets; chunks long narration; validates audio payload; joins WAV chunks.
- `services/video_renderer.py`: FFmpeg slideshow renderer for Flow-exported images plus narration, with 16:9 and 9:16 output.
- `tests/`: basic unit tests; GitHub Actions workflow runs compile and tests.

## Fixed provider decisions

- Images: Google Flow.
- Voice: Google AI Studio / Gemini TTS.
- The supported Flow help workflow is to create images inside a Flow project, export them, then import them into this app. No supported public Flow image-generation API has been verified for this implementation, so the app must not pretend to generate Flow images automatically.
- Gemini TTS is integrated through the Gemini API using the `google-genai` SDK. Use the current `gemini-3.8-flash-tts` model; do not use the retired 3.1 preview model.

## Known gaps — not yet production-ready

1. The new modules are not yet wired into the Streamlit UI.
2. There is no durable job queue or object storage. Streamlit's local filesystem is not a safe place for long-running production jobs.
3. YouTube 403 is not proven to be caused solely by the egress IP. The current code disables all yt-dlp plugins while requirements install the BGUTIL plugin. In addition, BGUTIL's HTTP provider needs a running provider service; installing the plugin alone does not start that service. A script-provider setup or separate worker/provider service must be configured and tested before claiming the 403 is fixed.
4. No real Gemini API call has been made because no API key is available to this repository tool session.
5. FFmpeg rendering requires real Flow-exported images and a narration WAV; end-to-end media rendering has not yet been exercised.

## Next integration steps

1. Wire topic input, project creation, Flow prompt/asset import, TTS generation, and render controls into Streamlit.
2. Add a persistent worker queue and object storage before offering unattended 7–10 minute jobs.
3. Test a short public-domain/owner-authorized YouTube sample from the actual deployed runtime; capture verbose PO-token provider diagnostics and the exact 403 stage.
4. Add generated SRT captions using the existing Whisper transcription service.
5. Validate long-form and vertical exports with ffprobe and sample playback.

## Secrets

Set `GOOGLE_API_KEY` in Streamlit Cloud Secrets. Never commit API keys or paste them into chat.
