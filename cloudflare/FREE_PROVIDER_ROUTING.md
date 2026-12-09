# Free AI and Neuron routing

Cloudflare Workers AI stays enabled on the Free plan. The account's free allocation is limited by daily Neurons; when exhausted, the inference call fails and the production stage must pause with its private Drive checkpoints preserved. Do not add paid fallback, paid model IDs, or billing activation.

## Where Workers AI is used

| Task | Provider / model | Neurons? | Routing |
| --- | --- | --- | --- |
| Telegram scene-image generation | Cloudflare Workers AI FLUX.1 Schnell (`@cf/black-forest-labs/flux-1-schnell`) | Yes | Dedicated Image Worker |
| Canonical character reference and missing rig-part artwork | Cloudflare Workers AI FLUX.2 Klein 4B (`@cf/black-forest-labs/flux-2-klein-4b`) | Yes | Dedicated Image Worker, one durable asset checkpoint at a time |
| Independent character-rig visual QC | Cloudflare Workers AI Moondream 3.1 (`@cf/moondream/moondream3.1-9B-A2B`) | Yes | Dedicated Image Worker after structural assets are checkpointed |
| Text fallback only | Cloudflare Workers AI Llama 3.1 8B (`@cf/meta/llama-3.1-8b-instruct`) | Yes | Last default text fallback, after Gemini, Groq and OpenRouter Free |

## Work that must stay local / zero-Neuron

- Pillow background removal, alpha-channel creation and PNG validation.
- Rig manifest validation, anchor placement, skeleton/IK assembly and animation timeline preparation.
- FFmpeg compositing and video rendering.
- Checkpoint lookup, SHA validation, Drive upload/download orchestration and status updates.

These steps do not call `env.AI.run` and should not consume Workers AI Neurons. Do not send local image processing or rig assembly through an AI model.

## Other providers and important boundaries

- Gemini and Groq remain the primary text providers.
- OpenRouter is accepted only for `openrouter/free` or model IDs explicitly ending in `:free`.
- SambaNova remains opt-in; verify its current free-tier eligibility before enabling it.
- Cloudflare text inference is deliberately last in the default order so image generation and rig visual QC retain priority.
- Google Flow is a separate image-only desktop connector. It is not currently invoked automatically by Telegram production. Do not report Telegram-generated images as Flow-generated.
- Scene-image visual AI QC is not currently available in the Telegram scene pipeline. Structural checks validate only file format/size/dimensions and must never be labelled visual QC or marked as a visual pass. The current review gate fails closed and preserves generated sources as unapproved until an independent reviewer is configured.
- Character rig QC is separate and does use Moondream. A rig pack is not ready until its independent visual checks pass.

## Quota and checkpoint behavior

- The free daily Neuron allocation can be exhausted. The live remaining balance and exact Neurons-per-request are not exposed to this workflow, so do not invent per-image cost estimates.
- On quota exhaustion, stop generation, record `paused_daily_neuron_limit`, and preserve every saved private Drive checkpoint.
- The Worker scheduler runs every minute. Legacy quota-paused projects and retryable failures that still carry the old daily-limit marker are immediately routed to the local Colab GPU queue; recovery is no longer tied to a Neuron reset.
- The normal Character Agent resumes from saved private Drive references and rig-part checkpoints; it generates only missing assets. The local character path uses ComfyUI for generation and a local CUDA vision model for QC.
- Never fall back to a paid model, a card-billed service, or a different provider without an explicit free-tier allowlist.

## Default text provider order

`gemini,groq,openrouter,cloudflare`

The order may be overridden through `AI_PROVIDER_ORDER`, but keep Cloudflare last unless there is a specific reason to spend Neurons on text inference.

## Parallel work and duplicate prevention

Scene prompt generation remains one scene per durable checkpoint. Image generation runs at a strict maximum of two distinct scenes concurrently inside one project-locked Workflow invocation. Each worker writes only its own scene JSON path with an atomic D1 `json_set` update; the project-level workflow lease prevents another production stage from overlapping. Daily image reservations remain atomic and bounded. Do not raise the two-scene cap without fresh subrequest-budget and provider-latency benchmarks.
