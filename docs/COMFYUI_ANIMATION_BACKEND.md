# ComfyUI API animation backend

UNTRACED includes an optional local ComfyUI provider. It is an alternative video backend; it does not replace the owned Pillow/FFmpeg renderer and is not silently selected as a fallback.

## Requirements

- A local ComfyUI instance reachable over HTTP (default example: `http://127.0.0.1:8188`).
- A workflow exported with **Save (API Format)**, including the required custom nodes and locally installed model files.
- A writable ComfyUI `input` directory shared with the UNTRACED process.
- FFmpeg and ffprobe available on PATH.
- A reference motion/pose video that the workflow's video loader can read.

Install and configure ComfyUI, AnimateDiff-Evolved, ControlNet-Aux, VideoHelperSuite and a compatible RIFE frame-interpolation node separately. Check each checkpoint and motion-module license before using generated media commercially. This repository does not download models or custom nodes automatically.

## Configure the provider

Node IDs are workflow-specific. Do not assume IDs `6`, `7`, `12`, and `25` exist in every saved workflow. Map the prompt-positive, prompt-negative and pose-video nodes, and select the output node:

```python
from services.comfyui_animation_provider import ComfyUIAnimationProvider

provider = ComfyUIAnimationProvider(
    server_url="http://127.0.0.1:8188",
    workflow_file="workflow_api.json",
    input_dir="/path/to/ComfyUI/input",
    node_ids={
        "positive_prompt": "6",
        "negative_prompt": "7",
        "pose_video": "12",
    },
    output_node_id="25",
    pose_video="input_pose.mp4",
)
```

Pass this provider to `AnimeProductionJob(provider=provider)`. Call the job with `fps=60` if the saved workflow's output node is configured for 60 fps. The adapter copies the configured pose video into the ComfyUI input directory, updates only the mapped workflow inputs, queues `/prompt`, polls `/history/{prompt_id}`, downloads the configured output node's media, and encodes H.264 MP4 using FFmpeg CRF 18.

## Workflow authoring notes

- Export **API Format**, not the regular UI workflow JSON.
- Confirm each custom node's actual `class_type` and input names in the saved API workflow. Custom node versions can change these.
- The output node may expose media under `gifs` (common for VideoHelperSuite) or another supported media output key. The adapter accepts `gifs`, `videos`, or `images`, but the selected item must be a downloadable filename.
- Put the pose video in the ComfyUI input directory or configure the provider to copy it there. A local path on a different machine/container is not automatically visible to ComfyUI.
- Matching `EmptyLatentImage.batch_size` and `frame_load_cap` is a useful workflow-specific check, not a universal guarantee. The actual decoded frame count, node batch behavior and AnimateDiff context settings must be tested with the installed node versions.
- A RIFE multiplier of four turns 15 fps into 60 fps only if the input is truly 15 fps and the workflow outputs all four interpolated frames per source interval. Setting the final container frame rate to 60 does not itself create new motion frames.
- IP-Adapter/reference conditioning is not included merely by installing AnimateDiff and ControlNet. Add and test the reference-conditioning nodes in the exported workflow if face/character identity locking is required.
- A single prompt and one pose clip are a one-shot workflow. Full multi-scene script production needs scene-by-scene jobs, continuity references, transition assembly and per-character identity conditioning; the provider does not claim to solve that automatically.

## Current verification boundary

Unit tests cover workflow input mutation, output metadata extraction, missing pose-video preflight and copying the pose video into the ComfyUI input folder. CI does not connect to a live ComfyUI server, download models, validate third-party custom nodes, or judge visual quality. A real GPU render and review are still required before calling this backend production-ready.
