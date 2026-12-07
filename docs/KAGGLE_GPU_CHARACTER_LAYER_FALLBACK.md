# UNTRACED Kaggle GPU character-layer fallback (experimental)

This is the selected no-paid alternative to Cloudflare Workers AI for **layer
decomposition**, not yet a drop-in replacement for the current 16-part rig generator.

## Why this route

The upstream [See-through](https://github.com/shitagaki-lab/see-through) project
decomposes a single anime character illustration into semantic, inpainted PSD layers.
It is Apache-2.0 licensed. Its official pipeline uses LayerDiff 3D, Marigold depth
estimation and body-part segmentation; it supports GPU group offload. At 1280px its
published default needs about 12–16 GB VRAM, while group offload reduces peak VRAM to
about 10 GB. Kaggle GPU availability and session limits are not guaranteed.

## Run it in Kaggle

1. Create a **private** Kaggle Dataset containing only the approved character
   reference PNGs downloaded from the project's private Drive folder. Do not make it
   public.
2. Create a Kaggle Notebook and attach that private dataset as input.
3. Enable the GPU accelerator and internet access in Notebook options.
4. Copy this repository's `tools/kaggle_see_through_runner.py` into the notebook
   working directory (or clone UNTRACED inside the notebook).
5. Run:

   ```bash
   python tools/kaggle_see_through_runner.py \
     --input-dir /kaggle/input/YOUR_PRIVATE_DATASET \
     --output-dir /kaggle/working/untraced_layers \
     --resolution 1024
   ```

6. Download the `untraced_layers` output and inspect the PSD/layer PNGs.

The runner uses the Kaggle GPU already attached to the notebook. It does not need
Cloudflare Neurons, a paid API, or a credit card. The Kaggle notebook must have
internet access to clone See-through and download its model weights. The first run
will take longer because dependencies and model weights are downloaded.

## Important production gate

**This output is not yet an animation-ready UNTRACED rig.** See-through emits semantic
layers such as head, hair, neck, topwear, handwear, bottomwear, legwear and footwear.
Those do not map one-to-one to UNTRACED's current required 16 anatomical PNG parts.
The runner therefore exports a manifest with `rig_ready: false` and never fabricates
missing left/right limbs. The next integration step is to implement and visually test
a semantic-layer-to-UNTRACED-rig adapter, then pass the existing independent QC
Supervisor before any rig is accepted.

## Privacy and safety

- Keep the Kaggle Dataset private; it contains character references.
- Do not upload story scenes or the existing 69 scene images.
- Do not place Kaggle API keys, Google OAuth secrets, Worker tokens or other
  credentials in notebook cells or datasets.
- This experimental route does not upload outputs to Drive or modify the live project.
- Existing Drive checkpoints and QC-passed scene images remain untouched.
