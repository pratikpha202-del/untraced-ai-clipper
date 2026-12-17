# Free AI and Neuron routing

Cloudflare Workers AI stays enabled on the Free plan. The account's free allocation is limited by daily Neurons; when exhausted, the inference call fails and the production stage must pause with its private Drive checkpoints preserved. Do not add paid fallback, paid model IDs, or billing activation.

## Where Workers AI is used

| Task | Provider / model | Neurons? | Routing |
| --- | --- | --- | --- |
| Telegram scene-background generation | Cloudflare Workers AI FLUX.2 Klein 4B (`@cf/black-forest-labs/flux-2-klein-4b`) | Yes | Dedicated Image Worker; text-only background route, portrait 576×1024, no character PNGs or rigs sent to the model |
| Missing canonical character reference / rig-part artwork | Cloudflare Workers AI FLUX.2 Klein 4B (`@cf/black-forest-labs/flux-2-klein-4b`) | Yes | Only for incomplete packs after verified same-owner private rig reuse is attempted; one durable asset checkpoint at a time |
| Independent character-rig visual QC | Cloudflare Workers AI Moondream 3.1 (`@cf/moondream/moondream3.1-9B-A2B`) | Yes | Dedicated Image Worker after structural assets are checkpointed |
| Text fallback only | Cloudflare Workers AI Llama 3.1 8B (`@cf/meta/llama-3.1-8b-instruct`) | Yes | Last default text fallback, after Groq and OpenRouter Free |

## Work that must stay local / zero-Neuron

- Pillow background removal, alpha-channel creation and PNG validation.
- Rig manifest validation, anchor placement, skeleton/IK assembly and animation timeline preparation.
- FFmpeg compositing and video rendering.
- Checkpoint lookup, SHA validation, Drive upload/download orchestration and status updates.

These steps do not call `env.AI.run` and should not consume Workers AI Neurons. Do not send local image processing or rig assembly through an AI model.

## Other providers and important boundaries

- Groq is the primary default text provider; OpenRouter Free is the default backup. Gemini is supported only when explicitly opted in after confirming the Google project is on a no-billing free tier.
- OpenRouter is accepted only for `openrouter/free` or model IDs explicitly ending in `:free`.
- SambaNova remains opt-in; verify its current free-tier eligibility before enabling it.
- Cloudflare Workers AI is excluded from the default text-provider order. This prevents deprecated or quota-limited Workers AI text models from blocking Scene Agent retries and preserves Neurons for the existing image-generation and rig-QC paths. It remains available only when explicitly added to `AI_PROVIDER_ORDER`.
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

`groq,openrouter` (default); add `gemini` explicitly only when the Google project is confirmed to have billing disabled.

The order may be overridden through `AI_PROVIDER_ORDER`. Do not add Cloudflare to the text order by default; the deprecated Llama 3.1 8B model is not a valid fallback. Configure a currently supported text model explicitly only after verifying its availability.

## Parallel work and duplicate prevention

Scene prompt generation remains one scene per durable checkpoint. Image generation runs at a strict maximum of two distinct scenes concurrently inside one project-locked Workflow invocation. Each worker writes only its own scene JSON path with an atomic D1 `json_set` update; the project-level workflow lease prevents another production stage from overlapping. Daily image reservations remain atomic and bounded. Do not raise the two-scene cap without fresh subrequest-budget and provider-latency benchmarks.

## Reference Reel multimodal analysis (free-only)

The original-Reel reference analysis rotates through configured free vision providers in this order:
1. Gemini 2.5 Flash (`GOOGLE_API_KEY`) with the full sampled frame set.
2. Groq Vision (`GROQ_API_KEY`, default model `qwen/qwen3.8-27b`) with up to three representative frames.
3. OpenRouter Free (`OPENROUTER_API_KEY`, default model `openrouter/free`) with up to three representative frames.

The GitHub Actions workflow must pass all three optional secrets to the analysis step. Missing credentials are skipped. A provider error or quota response moves to the next configured free provider. No paid model is permitted. The selected provider is recorded in `reference_metadata.analysis_provider`. Free-tier rate limits still apply; this routing does not guarantee a provider will always be available.
