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

To route character reference generation and separated rig-part generation through the
local ComfyUI host, set these render-runner environment variables:

- `UNTRACED_IMAGE_FORGE_MODE=local_comfyui`
- `UNTRACED_COMFYUI_URL`
- `UNTRACED_COMFYUI_WORKFLOW`
- `UNTRACED_COMFYUI_INPUT_DIR`
- `UNTRACED_COMFYUI_CACHE_DIR`
- `UNTRACED_COMFYUI_NODE_IDS` — JSON object mapping `positive_prompt`,
  `negative_prompt`, `reference_image` and `seed`
- `UNTRACED_COMFYUI_OUTPUT_NODE`

Local mode also selects the independent **Qwen2.5-VL 3B Instruct** visual-QC
supervisor. It loads the model in 4-bit on CUDA using `transformers`,
`accelerate` and `bitsandbytes`; it does not need a second ComfyUI vision
workflow, Cloudflare Workers AI, Neurons, or a paid API. The supervisor inspects
the canonical reference and assembled contact sheet, checks identity, face/hair,
outfit/palette, anatomy, joint alignment and all rig parts, and requires confidence
of at least 0.85 with no defects or corrections. Missing CUDA, model load errors,
malformed output, uncertain checks or defects fail closed.

For Colab, keep the SDXL + IP-Adapter API workflow separate from the scene workflow.
The prompt-only canonical-reference pass bypasses the IP-Adapter LoadImage branch;
rig-part generation uses the canonical reference through IP-Adapter. The Colab
worker uses its existing authenticated queue token for owner-checked private Drive
character checkpoint reads and writes. No additional Google OAuth secret needs to
be copied into Colab.

Private Drive remains the durable owner-scoped asset store. The image-generation
and visual-QC models execute on the ComfyUI host's CUDA GPU, so its GPU capacity,
storage and uptime are production dependencies even though there is no daily
provider quota. Do not mark assets passed if the local model cannot complete its
visual review.

## Verification boundary

Offline tests validate workflow input mapping, output extraction, configuration
validation and cache reuse. They do not run a live ComfyUI server or certify a
particular checkpoint's anime quality. Production acceptance requires a real GPU
render of multiple distinct characters, face/outfit continuity across scenes,
transparent separated parts, and successful rig/scene QC.
