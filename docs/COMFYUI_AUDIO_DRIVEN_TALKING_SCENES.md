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

## Integrated hybrid production routing

The adapter can now be routed from the reusable `AnimeProductionJob`. Keep action/wide/multi-character scenes on the local rig renderer and explicitly opt individual single-character dialogue close-ups into ComfyUI:

```python
from services.anime_production_job import AnimeProductionJob
from services.comfyui_talking_scene_provider import ComfyUITalkingSceneProvider

talker = ComfyUITalkingSceneProvider(
    server_url="http://127.0.0.1:8188",
    workflow_file="workflow_lipsync_api.json",
    input_dir="/path/to/ComfyUI/input",
    node_ids={"reference_image": "10", "audio_input": "11"},
    output_node_id="25",
)

result = AnimeProductionJob().run(
    animation_plan,
    assets_dir="project_assets",
    scene_backgrounds=scene_backgrounds,
    character_rigs=character_rigs,
    output_file="renders/episode.mp4",
    dialogue=dialogue_lines,
    voice_profiles=voice_profiles,
    synthesizer=local_tts_synthesizer,
    talking_scene_provider=talker,
    talking_scene_config={
        "scene_004": {
            "reference_image": "characters/pratu/reference.png",
            "prompt": "Preserve Pratu's exact 2D anime face, hairstyle and outfit",
        },
    },
)
```

Routing rules:
- Only scene IDs listed in `talking_scene_config` use ComfyUI; all other scenes use the existing local rig renderer.
- A configured talking scene must contain exactly one character and dialogue from that same character. Multi-speaker close-ups fail closed rather than animating the wrong face.
- `reference_image` is a project-assets-relative path and is checked against path traversal.
- The job reuses its synthesized dialogue-only master timeline, crops each talking scene's audio window, and does not synthesize the same lines a second time.
- Each clip is normalized to the project's aspect ratio and requested FPS, then concatenated in authored scene order. The episode soundtrack is muxed afterward by the existing production job.
- This is a hard-cut scene assembly for mixed-provider episodes; authored transition effects are not yet reproduced across provider boundaries.

The adapter still does not install custom nodes or download models. A real ComfyUI GPU render is required to assess anime identity preservation, lip-sync and visual quality.

EchoMimic and SadTalker are separate model/node ecosystems, not interchangeable guaranteed drop-ins. Verify their licenses, dependencies, model files, GPU requirements, input dimensions and audio formats. Do not assume that either produces convincing results on anime/cartoon faces without an actual test render. This adapter does not install custom nodes or download models.

The adapter only automates workflow submission, file staging and MP4 retrieval. It does not prove phoneme-level correctness, natural facial expression, identity preservation, Marathi/Hindi pronunciation quality or production-grade visual quality. A real GPU render and audio/video review are required. Unit tests mock the filesystem/workflow boundary and do not contact a ComfyUI server.
