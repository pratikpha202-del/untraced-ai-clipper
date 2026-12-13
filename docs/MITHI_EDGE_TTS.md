# Mithi v1 Edge local TTS

UNTRACED can use the Apache-2.0 Mithi v1 Edge model for local Marathi, Hindi
and English narration. The model supports 11 languages, 10 voices and emits
24 kHz mono audio. Model weights are not committed to this repository.

## Install the model (explicit opt-in)

Use Python 3.10+ in the runtime that will render videos:

```bash
pip install -U huggingface_hub
hf download Oomni/mithi-v1-edge --local-dir models/mithi-v1-edge
cd models/mithi-v1-edge
pip install "torch>=2.4" "transformers>=5.0" "safetensors>=0.4" "sentencepiece>=0.2" "numpy>=1.26" "soundfile>=0.12" "misaki[en]>=0.9.4" "espeakng-loader>=0.2.4" "phonemizer-fork>=3.3.2" "spacy>=3.8" "num2words>=0.5"
python -m spacy download en_core_web_sm
```

The model's official instructions state that it runs on CPU as well as GPU.
See https://huggingface.co/Oomni/mithi-v1-edge for current requirements and
license/attribution details. Do not run the download helper unless model
download is intended; it is deliberately not automatic.

## Use with dialogue timeline

```python
from services.dialogue_audio import DialogueAudioPipeline
from services.mithi_edge_tts import MithiEdgeSynthesizer

tts = MithiEdgeSynthesizer("models/mithi-v1-edge", device="cpu", threads=4)
pipeline = DialogueAudioPipeline(tts)

result = pipeline.render(
    [
        {"character_id": "pratu", "language": "mr", "text": "तू आज खूप छान दिसतेस!", "start_seconds": 0.5},
        {"character_id": "rutuja", "language": "mr", "text": "खरंच? धन्यवाद!", "start_seconds": 2.4},
    ],
    voice_profiles={"pratu": "satvik", "rutuja": "charvi"},
    output_file="dialogue_timeline.wav",
    duration_seconds=5,
)
print(result)
```

Supported voice IDs: satvik, anirban, nakul, vasant, siddhant, charvi,
ahana, vaidehi, malini, jahnavi. Supported language codes: hi, en, bn, gu,
kn, ml, mr, or, pa, ta, te.

The adapter validates that each generated file is a readable 24 kHz mono WAV.
Actual voice quality and Marathi name pronunciation still require listening
tests on the target runtime. This adapter does not add phoneme/viseme lip-sync.


## Production integration

The production Dialogue Audio stage now prepares the locked dialogue metadata without calling Gemini TTS. When the cloud render job starts, it installs the CPU-only dependencies only if the project contains dialogue, restores/downloads the pinned Mithi model, and loads the model once for all character lines.

- Marathi, Hindi and English language codes are selected from the approved script.
- Each locked character receives a stable Mithi voice based on the Character Bible's perceived-gender profile.
- Dialogue is placed within the saved Flow scene intervals and mixed with the approved narration.
- The finished WAV is saved to the user's private Drive folder before video encoding. A later render retry downloads and reuses that checkpoint.
- No Gemini TTS request, paid inference provider, GPU, Colab notebook, or local phone compute is required.

Timing is currently scene-interval based, not phoneme-level forced alignment. The Mithi model's own model card notes that its compact voice may be less expressive than larger models and can mispronounce rare names. Human listening review remains important before final publication.

A real CPU smoke test synthesizes Marathi, Hindi and English samples: render-runner/mithi_edge_smoke.py.
