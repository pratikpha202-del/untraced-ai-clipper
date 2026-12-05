# Dialogue audio in the anime production runner

`AnimeProductionJob.run` can now synthesize scene-timed dialogue and mux it into the final MP4 in one call.

Pass a local synthesizer that follows the `DialogueAudioPipeline` contract. The Mithi v1 Edge adapter from `services.mithi_edge_tts.MithiEdgeSynthesizer` implements this contract.

```python
from pathlib import Path

from services.anime_production_job import AnimeProductionJob
from services.mithi_edge_tts import MithiEdgeSynthesizer

tts = MithiEdgeSynthesizer(model_dir="models/mithi-v1-edge", device="cpu", threads=4)

result = AnimeProductionJob().run(
    animation_plan,
    assets_dir="project/assets",
    scene_backgrounds=scene_backgrounds,
    character_rigs=character_rigs,
    output_file="exports/episode.mp4",
    dialogue=[
        {
            "character_id": "pratu",
            "language": "mr",
            "text": "कसा आहेस?",
            "start_seconds": 2.0,
        },
        {
            "character_id": "rutuja",
            "language": "mr",
            "text": "मी ठीक आहे.",
            "start_seconds": 3.2,
        },
    ],
    voice_profiles={
        "pratu": {"mr": "satvik"},
        "rutuja": {"mr": "charvi"},
    },
    synthesizer=tts,
    fps=24,
)
```

## Optional backing track

Set `audio_file` as well as `dialogue` to mix a supplied narration/music/ambience track under the synthesized dialogue. The current automatic mix keeps dialogue at unity gain and lowers the supplied backing track to 22% before mixing. The result is padded/trimmed to the planned episode duration.

## Execution order and limitations

1. Validate the animation plan, assets, dialogue metadata and local synthesizer configuration.
2. Synthesize each line using the injected local TTS backend and build a WAV timeline at each line's `start_seconds` offset.
3. Render the local 2D animation.
4. Mux the dialogue timeline (and optional backing track) into the MP4.
5. Probe the final MP4 and require an audio stream when audio was requested.

No hosted TTS service is called by this runner. Model weights and dependencies must be installed separately; the Mithi adapter does not download weights automatically. This integration does not implement phoneme/viseme lip-sync. Character mouth animation remains a separate stage, and final speech/visual quality still requires human review.

## Forced phoneme alignment

The timed viseme renderer consumes phone intervals. To obtain those intervals from an audio file and its exact transcript, the repository includes an optional Montreal Forced Aligner adapter:

```python
from services.forced_alignment import MontrealForcedAligner

aligner = MontrealForcedAligner(
    acoustic_model="models/mr_acoustic_model.zip",
    dictionary="models/mr_dictionary.dict",
    phone_tier="phones",
)
aligned = aligner.align("exports/pratu_line.wav", "कसा आहेस?")
phoneme_events = aligned["phoneme_events"]
```

The adapter runs the locally installed `mfa align_one` command, reads the resulting Praat long-format TextGrid, selects the configured phone interval tier, and returns `{start, end, phoneme}` events. Pass these to the 2D renderer's `audio_lipsync.phoneme_events` input with a project-specific `phoneme_map`.

**Important model limitation:** this is an adapter, not a bundled Marathi/Hindi acoustic model. Users must supply a compatible acoustic model and pronunciation dictionary for the target language and dialect. MFA's language/tokenization support alone does not prove that a suitable pretrained acoustic model exists. If no compatible model is installed, the adapter fails clearly rather than fabricating phoneme timings. Phone labels are preserved; project-specific phone-to-viseme mapping remains explicit.

No MFA model is downloaded automatically. Marathi/Hindi model accuracy and perceptual lip-sync remain unverified until compatible models are installed and a real listening/render test is completed.
