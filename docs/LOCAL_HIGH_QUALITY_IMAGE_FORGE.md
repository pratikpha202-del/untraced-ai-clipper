# UNTRACED local high-quality image forge

UNTRACED now has a **quota-independent image-generation adapter** for a user-operated
ComfyUI instance. It is designed to be injected as the existing
`image_generator(prompt=..., reference_image=...)` callable, so character reference
and separated rig-part generation can use locally hosted model weights instead of
Cloudflare Workers AI daily Neuron allocations.

## What this solves

- No Workers AI daily quota, account credits, paid API or paid fallback is used by
  this adapter. Inference runs on the machine hosting ComfyUI.
- Reference images are staged into ComfyUI's shared input directory.
- The API-format workflow is versioned by file hash. Prompt + reference + workflow
  hash create a content-addressed PNG cache key, so retries reuse completed outputs.
- Generation failures are explicit. This adapter never silently falls back to a
  metered hosted service.
- Existing private Drive checkpointing and strict rig QC remain the responsibility
  of the existing character asset stage.

## Hardware and model reality

This is self-hosted, not a free hosted GPU. High-quality anime generation requires
a compatible GPU, ComfyUI, model weights and any required custom nodes. An iPhone
or the current CPU-only render container cannot perform this inference by itself.
A free ephemeral notebook may be useful for experiments, but it is not a reliable
always-on production worker. Do not claim the quota problem is solved until a real
ComfyUI GPU host is configured and a full character asset pack has passed QC.

Choose model/checkpoint/LoRA/IP-Adapter assets only after checking their current
license and commercial-use conditions. The repository does not download model
weights or custom nodes automatically.

## Configure

Export a ComfyUI workflow using **Save (API Format)**. Map the actual node IDs and
input names from that workflow; IDs below are examples only.

```python
from services.comfyui_image_forge import ComfyUIImageForge

image_generator = ComfyUIImageForge(
    server_url="http://YOUR_GPU_HOST:8188",
    workflow_file="/workflows/untraced_character_asset_api.json",
    input_dir="/ComfyUI/input",
    cache_dir="/untraced-cache/images",
    node_ids={
        "positive_prompt": "6",
        "negative_prompt": "7",
        "reference_image": "10",  # optional only for prompt-only workflows
        "seed": "3",              # optional
    },
    output_node_id="25",
)
```

The workflow must include the model's image-generation graph, accept the mapped
positive/negative prompts, optionally accept the canonical reference image, and
return a PNG from the mapped output node. For identity-critical parts, use a tested
reference-conditioning graph (for example, a compatible IP-Adapter/reference
conditioning workflow); merely placing a reference filename in a prompt is not
identity preservation.

Set the runtime to construct this callable and pass it to
`generate_character_asset_packs_from_bible` or
`generate_character_references_from_bible`. Keep the generated files flowing
through the existing independent QC and private Drive SHA-256 checkpoints. Do not
disable QC to make a job appear complete.

## Runtime selection and local visual QC

To route both character reference generation and separated rig-part generation through
the local ComfyUI host, set these render-runner environment variables:

- `UNTRACED_IMAGE_FORGE_MODE=local_comfyui`
- `UNTRACED_COMFYUI_URL`
- `UNTRACED_COMFYUI_WORKFLOW`
- `UNTRACED_COMFYUI_INPUT_DIR`
- `UNTRACED_COMFYUI_CACHE_DIR`
- `UNTRACED_COMFYUI_NODE_IDS` — JSON object, for example
  `{"positive_prompt":"6","negative_prompt":"7","reference_image":"10","seed":"3"}`
- `UNTRACED_COMFYUI_OUTPUT_NODE`

Local mode also requires a separate ComfyUI vision workflow for rig QC:

- `UNTRACED_COMFYUI_QC_WORKFLOW`
- `UNTRACED_COMFYUI_QC_NODE_IDS` — JSON object mapping `image_input` and `prompt`
- `UNTRACED_COMFYUI_QC_OUTPUT_NODE`

The QC graph must load the staged contact sheet, pass the supplied inspection
instructions to a local vision-language model, and expose its JSON answer as text
on the configured output node. The local supervisor fails closed on missing text,
invalid JSON, low confidence, missing checks or any defect. It can request targeted
regeneration of exact rig parts. It is not allowed to mark uncertain assets passed.

Local mode selects both local image generation and local vision QC; it does not
silently use Cloudflare Workers AI if either local workflow is unavailable. Private
Drive remains the durable owner-scoped asset store. The image generation and QC
models execute on the ComfyUI host, so its GPU capacity, storage and uptime are
production dependencies even though there is no daily provider quota.

## Verification boundary

Offline tests validate workflow input mapping, output extraction, configuration
validation and cache reuse. They do not run a live ComfyUI server or certify a
particular checkpoint's anime quality. Production acceptance requires a real GPU
render of multiple distinct characters, face/outfit continuity across scenes,
transparent separated parts, and successful rig/scene QC.
