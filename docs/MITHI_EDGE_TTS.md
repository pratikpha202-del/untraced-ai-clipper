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
