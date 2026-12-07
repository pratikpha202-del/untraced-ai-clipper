# Offline scene background authoring

`untraced_2d_engine.scene_background_authoring` is a free-runtime stage for
turning an approved flattened scene frame into a **separate** environment plate.
It accepts injected local models rather than calling a hosted or paid image API.

## Model adapters

- Foreground segmentation: local SAM/SAM2 or an equivalent person/character
  segmentation model. Return a union grayscale mask covering every visible
  foreground character.
- Background reconstruction: local LaMa or another inpainting model. Reconstruct
  the environment under the mask and return a full-size RGB image.
- Independent QC: inspect source, mask and candidate background; return
  `{"status":"pass","confidence":0.97,...}` only when all characters are removed,
  scene geometry/lighting remain coherent, and no obvious artifacts remain.

## Run contract

Each saved scene needs a local approved `source_image`, its 1-based `scene`
number, and `visual_description`. The stage writes one PNG plate per scene and
an atomic `background_manifest.json`. It resumes only when source hash, output
hash, QC status and confidence still match. A failed or uncertain scene is not
accepted and its source image remains untouched.

The module does not bundle model weights or claim that segmentation/inpainting
is already connected to Telegram. A runner must provision free local model
weights (for example in a Colab Free or self-hosted session) and inject the
three callbacks. It does not create character rig parts: those remain a separate
identity-locked, 16-part asset gate. It never falls back to a slideshow or
silently accepts the original flattened image as a background.
