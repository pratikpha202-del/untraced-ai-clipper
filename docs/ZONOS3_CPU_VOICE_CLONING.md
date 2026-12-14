# ZONOS3-Mini CPU voice cloning

UNTRACED can use the open-source ZONOS3-Mini native GGUF runtime to synthesize
speech from a private reference recording without a GPU. Marathi is one of the
model listed languages. The GGML backend supports CPU, CUDA, Metal and Vulkan.

## Model files

Place these files in a private runtime model directory (never commit model weights
or user audio to this repository):
- `backbone-ptq.gguf`
- `zac-keep2.gguf`
- `spk-encoder.gguf`

Build the native CLI from the upstream ZONOS3 repository `servers/ggml` instructions,
then set `ZONOS3_CLI` to its executable path. The adapter expects the three model
files and a local private reference WAV.

## Adapter contract

```python
from services.zonos3_cpu_tts import Zonos3CpuVoiceCloner
voice = Zonos3CpuVoiceCloner(
    model_dir="models/zonos3/gguf",
    reference_audio="/private/voice-reference.wav",
    threads=2,
)
result = voice("नमस्कार, ही माझ्या आवाजातील चाचणी आहे.", "mr", "sample.wav")
```

The reference audio is passed to the native speaker encoder at inference time;
there is no per-user fine-tuning step. The adapter does not download weights,
call a hosted API, or store the reference. The caller must fetch the consented
audio from private storage and remove temporary copies after synthesis. CPU
performance must be benchmarked on the actual runner before production use.

## Current integration boundary

This commit adds and tests the CPU cloning adapter only. Production narration
is not switched automatically: the render runner still needs an authenticated
private-Drive reference-audio retrieval path and an explicit per-project
`voice.provider` selection. Existing Mithi behavior remains unchanged until
a real Marathi sample is generated and reviewed.