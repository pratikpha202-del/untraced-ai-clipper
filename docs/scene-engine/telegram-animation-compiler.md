# Telegram project → animation plan compiler

The reusable adapter in `services/telegram_animation_compiler.py` converts saved
`production.character_bible` and `production.scenes` checkpoints into the validated
provider-neutral plan consumed by the existing animation and owned-render services.

## Inputs

- A saved Telegram project object with an approved Character Bible and saved scene prompts.
- Local paths to the already-downloaded canonical character references, keyed by Character Bible ID.
- Optional target aspect ratio (defaults to 9:16).

## Outputs

- A validated animation plan with stable scene IDs, narration, visual/action/emotion/camera
  prompts, character IDs, and identity-locked reference paths.
- Original scene timing alongside the provider-compatible 4/6/8-second clip duration.
- Explicit render prerequisites for separate background plates and QC-approved transparent
  character rig parts.

## Safety boundaries

This adapter does **not** generate art, background plates, or character rig parts. It does
not infer missing anatomy from flattened scene images. It never treats a full scene image as
a background while also placing the character rig over it. A render remains blocked until
every scene has a separate background plate and every referenced character has a complete,
QC-approved rig manifest. Slideshow fallback remains disabled.

The adapter is an integration building block; it does not by itself dispatch a live Telegram
project to a render worker or prove a completed MP4. A real project render and independent
visual/temporal QC are still required.
