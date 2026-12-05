# Audio-driven talking-scene backend

UNTRACED has an optional ComfyUI adapter for dialogue/talking shots. It accepts a character reference image and a generated dialogue audio file, stages both into ComfyUI's shared input directory, runs a user-exported API workflow, and normalizes the returned clip to H.264/AAC MP4.

## Important correction: audio upload

ComfyUI's standard `/upload/image` endpoint is for image uploads. Do not send MP3/WAV bytes there and expect a LoadAudio node to work. This adapter instead copies the reference image and audio file into the configured ComfyUI `input` directory. This requires the UNTRACED process and ComfyUI to share that filesystem. If ComfyUI runs in another container or machine, configure a shared mounted input directory or implement a custom authenticated upload route supported by that installation.

## Configure

Export an API-format workflow that contains:
- a LoadImage-compatible node for the character reference;
- a LoadAudio-compatible node for the dialogue audio;
- an EchoMimic, SadTalker or other audio-driven talking-head graph that is compatible with the supplied 2D image;
- a video output node exposing a downloadable `gifs`, `videos` or `images` item.

Node IDs and input names vary by custom-node package/version. Inspect your actual API JSON and map them; the sample IDs from internet snippets are not universal.

```python
from services.comfyui_talking_scene_provider import ComfyUITalkingSceneProvider

talker = ComfyUITalkingSceneProvider(
    server_url="http://127.0.0.1:8188",
    workflow_file="workflow_lipsync_api.json",
    input_dir="/path/to/ComfyUI/input",
    node_ids={
        "reference_image": "10",
        "audio_input": "11",
        # Optional prompt node:
        # "positive_prompt": "6",
    },
    output_node_id="25",
)

result = talker.generate(
    reference_image="assets/characters/arya/reference.png",
    audio_file="audio/arya_dialogue.wav",
    output_file="renders/arya_talking.mp4",
    scene_prompt="2D anime character, preserve face and outfit, subtle speaking expression",
)
```

## Pipeline placement and limits

1. Generate or load the stable character reference image.
2. Generate dialogue audio using the configured local TTS backend (for example the existing UNTRACED dialogue audio pipeline).
3. Run this provider for close-up/talking shots.
4. Use the existing scene animation provider for action/wide shots, then assemble clips and soundtrack with the final compositor.

EchoMimic and SadTalker are separate model/node ecosystems, not interchangeable guaranteed drop-ins. Verify their licenses, dependencies, model files, GPU requirements, input dimensions and audio formats. Do not assume that either produces convincing results on anime/cartoon faces without an actual test render. This adapter does not install custom nodes or download models.

The adapter only automates workflow submission, file staging and MP4 retrieval. It does not prove phoneme-level correctness, natural facial expression, identity preservation, Marathi/Hindi pronunciation quality or production-grade visual quality. A real GPU render and audio/video review are required. Unit tests mock the filesystem/workflow boundary and do not contact a ComfyUI server.
