# Dialogue audio and phoneme alignment

`AnimeProductionJob.run` can synthesize scene-timed dialogue and mux it into the final MP4. The Mithi v1 Edge adapter at `services.mithi_edge_tts.MithiEdgeSynthesizer` supplies local TTS audio.

## Local speech synthesis

Pass a local synthesizer that follows the `DialogueAudioPipeline` contract. Model weights and dependencies must be installed separately; the adapter does not download weights automatically.

## Forced phoneme alignment

The timed viseme renderer consumes phone intervals. To obtain those intervals from an audio file and its exact transcript, the repository now includes an optional Montreal Forced Aligner adapter:

```python
from services.forced_alignment import MontrealForcedAligner

aligner = MontrealForcedAligner(
    acoustic_model="models/mr_acoustic_model.zip",
    dictionary="models/mr_dictionary.dict",
    phone_tier="phones",
)

aligned = aligner.align(
    "exports/pratu_line.wav",
    "कसा आहेस?",
)
phoneme_events = aligned["phoneme_events"]
```

The adapter runs the locally installed `mfa align_one` command, reads the resulting Praat long-format TextGrid, selects the configured phone interval tier, and returns `{start, end, phoneme}` events. Those events can be passed to the 2D renderer's `audio_lipsync.phoneme_events` input with a project-specific `phoneme_map`.

**Important model limitation:** this is an adapter, not a bundled Marathi/Hindi acoustic model. Users must supply a compatible acoustic model and pronunciation dictionary for the target language and dialect. MFA's language/tokenization support alone does not prove that a suitable pretrained acoustic model exists. If no compatible model is installed, the adapter fails clearly rather than fabricating phoneme timings. Phone labels are preserved; project-specific phone-to-viseme mapping remains explicit.

No MFA model is downloaded automatically. This keeps model licensing, size, and network use under the project's control.

## Production sequence

1. Generate a dialogue line with the local TTS backend.
2. Align the generated audio against the exact synthesized text using a compatible local acoustic model/dictionary.
3. Convert the returned phone events to rig viseme states using the configured phone map.
4. Render the animation and mux the dialogue audio.
5. Review the actual Marathi/Hindi output for pronunciation, timing, and visual sync.

The adapter and parser have automated tests, but Marathi/Hindi model accuracy and perceptual lip-sync remain unverified until compatible models are installed and a real listening/render test is completed.
