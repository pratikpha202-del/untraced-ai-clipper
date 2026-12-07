# Pro Studio code review and safe integration

The supplied `untraced_pro_studio.py` is a useful feature sketch, but it is not safe to copy as a second production application. UNTRACED already has a project compiler, locked character/rig assets, frame renderer, audio mux, visual-QC gates, durable scene checkpoints, and approval flow. A separate Streamlit renderer would bypass those controls and create a competing production path.

## Integrated in this change

- Optional local procedural ambient score generation through the installed FFmpeg binary. It uses no hosted image/text/audio API and requires no API key or credits.
- Three deterministic score palettes: `dark_mystery`, `romantic_emotional`, and `high_energy_scifi`.
- The generated WAV is passed through the existing `encode_video` audio mixer. When narration is present, the existing FFmpeg sidechain compressor ducks music under the voice.
- Temporary generated WAV files are removed after muxing, including when FFmpeg fails.
- Existing callers remain compatible; procedural music is opt-in and cannot be combined with an explicit music file in the same call.

Example:

```python
encode_video(
    frames_dir,
    output_mp4,
    fps=24,
    narration=narration_wav,
    procedural_bgm_mood="dark_mystery",
)
```

## Already present in the owned engine

- Multi-layer character rigs and bounded idle/acting motion; a flattened transparent PNG alone is not automatically separated into an articulated rig.
- Camera keyframes and depth-layer parallax.
- Deterministic cinematic finishing, vignette and film grain.
- Narration audio envelope / phoneme-to-viseme lip-sync support.
- Scene dialogue subtitles and adaptive scene-duration compilation.
- Configurable speed-oriented H.264 encoding and bounded scene-image concurrency with durable per-scene checkpoints.

## Not copied from the supplied prototype

- Pollinations text/image endpoints: availability, rate limits, and permanent zero-cost use are not guaranteed.
- Edge TTS: it is a remote service, not offline TTS, and unlimited free usage is not guaranteed.
- A standalone Streamlit render button that bypasses the project compiler, QC, approval, and checkpoint recovery.
- Unbounded per-scene process pools or unchecked MP4 stream-copy concatenation.
- Claims of phoneme-accurate lip-sync, automatic PNG rigging, or a 25–45 second one-minute render target; those claims are not established by the supplied implementation or benchmarked on the production runner.

## Validation boundary

Unit tests verify command construction, mood/duration validation, voice-ducking integration, and temporary-file cleanup. They do not establish a production render-time guarantee or confirm the availability of external services. End-to-end timing must be measured on the actual render runner with a representative project.
