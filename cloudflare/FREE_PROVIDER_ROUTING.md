# Free text-provider routing

The text pipeline keeps Gemini and Groq and adds optional fallbacks:

- OpenRouter: set the `OPENROUTER_API_KEY` GitHub Actions secret. The default `openrouter/free` router is used; an override in `OPENROUTER_TEXT_MODEL` is accepted only when it is `openrouter/free` or ends in `:free`.
- SambaNova: set the `SAMBANOVA_API_KEY` GitHub Actions secret. Default model is `gpt-oss-120b`; override with `SAMBANOVA_TEXT_MODEL` only after checking the provider's current model catalogue and free-tier eligibility.

The deployment workflow installs the optional provider keys as Cloudflare Worker secrets. Do not put keys in source control, D1 project JSON, or logs. Provider order can be changed with the Worker variable `AI_PROVIDER_ORDER`, for example `gemini,groq,openrouter`. SambaNova is deliberately opt-in (`gemini,groq,openrouter,sambanova`) because its free-tier models are described as preview/evaluation capacity and should not be treated as guaranteed production service. Providers without credentials/bindings are skipped. Cooldowns are tracked independently in `ai_provider_health`.

## Free-only safeguards

- OpenRouter rejects model IDs that do not explicitly identify a free model (or the `openrouter/free` router).
- Do not add paid model IDs or billing-enabled fallbacks.
- Free allowances and model catalogues can change; check the provider dashboard before enabling an adapter.
- SambaNova's free-tier quotas are small and some models are marked preview/evaluation-only. Treat it as optional fallback, not guaranteed production capacity.
- Cloudflare Workers AI is disabled in the generated Worker configs and excluded from text-provider routing. Do not re-add its `AI` binding or provider ID; this project is free-only and must not consume Neurons.
- The dedicated Image Worker has no Workers AI binding in generated deployment config. Its FLUX/Moondream routes therefore return unavailable rather than consuming Neurons. Scene image generation must use the separately operated Google Flow image-only connector; it is not yet invoked by Telegram production automatically. Visual QC must use local structural checks plus explicit review until a genuinely free, non-Cloudflare visual QC route is integrated.
- Scene QC checks the generated frame against its scene prompt and locked character descriptions. Low-confidence or defective images are rejected for targeted regeneration; unavailable vision or exhausted Neurons leaves the image unapproved and preserves the source. There is no structural-only approval fallback and no paid fallback.


## Parallel work and duplicate prevention

Scene prompt generation remains one scene per durable checkpoint. Image generation runs at a strict maximum of two distinct scenes concurrently inside one project-locked Workflow invocation. Each worker writes only its own scene JSON path with an atomic D1 `json_set` update; the project-level workflow lease prevents another production stage from overlapping. Daily image reservations remain atomic and bounded. Do not raise the two-scene cap without fresh subrequest-budget and provider-latency benchmarks.

## Required follow-up before production activation

1. Add `OPENROUTER_API_KEY` and/or `SAMBANOVA_API_KEY` in GitHub Actions secrets if those providers should be enabled.
2. Deploy the Worker configs without an `AI` binding. Keep the Google Flow image-only connector separate; it is not currently invoked by Telegram production automatically.
3. Verify provider health and free quota in the live environment.
4. Run an end-to-end project check; CI success alone does not prove the live horror project resumed.
