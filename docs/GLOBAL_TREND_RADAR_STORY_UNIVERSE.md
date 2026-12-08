# UNTRACED Global Trend Radar and Story Universe

## Purpose

Add an independent discovery and creative-intelligence module to UNTRACED. It finds emerging topics from public, permitted sources, explains why they are moving, and turns selected topics into original video concepts. It must not block, mutate, or become a dependency of the existing video-render pipeline.

## Product requirements

### 1. Global Trend Radar
- Regions: Worldwide, India, and selectable countries/markets.
- Categories: Horror, mystery, thriller, anime, entertainment, science, technology/AI, gaming, culture, explainers, and major world events.
- Sources/adapters (use only public pages, documented APIs, RSS feeds, or permitted access): Google Trends/Trending Now, YouTube Studio/YouTube public trend surfaces where accessible, TikTok Creative Center public trend pages where accessible, Reddit public trending/rising discussions where permitted, and public X trend/search surfaces only where accessible without paid credentials.
- Every trend record must include source name, canonical source URL, region, category, observed_at, source_updated_at when available, and freshness/availability status.
- Never imply complete worldwide coverage. Clearly label unavailable, sampled, delayed, or inaccessible platform data. Do not scrape behind login, bypass rate limits, or violate platform terms.
- Free-first: no paid APIs, subscriptions, paid model fallback, billing, R2, or card requirement. If a source requires payment/auth unavailable to the user, mark it unavailable and continue with other sources.

### 2. Trend scoring and ranking
Compute a transparent 0-100 opportunity score from:
- velocity / rate of search or discussion growth (30%)
- cross-platform corroboration (20%)
- audience fit for UNTRACED (20%)
- freshness / trend lifecycle (15%)
- competition / saturation (10%)
- creative adaptation potential (5%)
Show component scores, evidence, timestamp, and confidence. Missing data must reduce confidence rather than be invented. Distinguish rising, peaking, stable, and declining trends. Avoid presenting the score as a guaranteed view prediction.

### 3. AI Video Idea Generator
For each shortlisted trend generate:
- 3-5 original concepts with distinct hooks, not copied scripts or titles
- format recommendation: 7-10 minute YouTube long-form and 1-2 Shorts/Reels
- Marathi, Hindi, and English angle/script options
- title, thumbnail concept, first-5-second hook, outline, audience, and estimated production complexity
- category adaptation: Horror / Mystery / Thriller / Anime / Explainer as appropriate
- factual explainer concepts must separate verified facts from speculation, cite source links, and flag sensitive/current claims for human review.
- trend-to-story adaptation must not exploit tragedies or turn real victims into fictional horror entertainment.

### 4. Story Universe
- Maintain reusable fictional worlds, canon, timelines, locations, recurring characters, relationships, and continuity rules.
- Allow a trend-inspired story to be proposed as standalone or as a clearly labeled fictional-universe episode.
- Never silently rewrite approved canon. Changes require an explicit versioned proposal and user approval.
- Character identity lock and story continuity must be passed to the existing Character Bible / production workflow only after approval.

### 5. AI Story Director
- Recommend scene intent, shot size, camera angle/movement, lighting, pacing, transitions, and suspense beats from an approved script.
- Produce an editable shot plan; never alter approved script or assets without approval.

### 6. Character Memory Lock
- Reuse canonical character references, face/hair/clothes/palette/proportions and approved rig assets across scenes and episodes.
- Detect identity drift and flag it for the existing independent QC Supervisor.
- Never substitute a different character or silently regenerate approved references.

### 7. Smart Sound Director
- Suggest dialogue mix, ambience, foley, music mood, silence, and scene-synced sound effects.
- Use only free/licensed/original assets with provenance; no unlicensed commercial music.
- Keep sound suggestions editable and QC-able.

### 8. Cinematic Quality Inspector
- Independent QC for scene continuity, character identity, anatomy, motion, lip-sync, sound sync, transitions, framing, and 9:16 output.
- Return defect reasons and targeted correction instructions; preserve passing checkpoints.
- Do not mark a render complete until an actual playable MP4 and technical QC report exist.

### 9. Content Performance Advisor
- Before production: evaluate hook clarity, audience fit, title/thumbnail options, competition, and retention risks using available evidence.
- After publishing (only when user-connected analytics are available): compare actual impressions, CTR, retention, watch time, and engagement; do not fabricate analytics.
- Treat predictions as estimates, not guarantees.

### 10. Automatic Marketing Studio
- From an approved long video create proposed Shorts/Reels cuts, titles, descriptions, captions, tags, and thumbnails.
- Adapt metadata per platform; preserve user approval before publishing.
- Telegram sends status and video previews only; do not send generated image assets.

## Telegram experience
- One editable/live status message where supported; no message flooding.
- Daily digest by default: Top 5 Worldwide + Top 5 India opportunities, with source links, score, confidence, age of data, and suggested formats.
- User can request on-demand refresh and filter by region/category.
- Commands /trends, /ideas, /trend <topic>, /universe, /approveidea, /skipidea (final command syntax to match existing bot conventions).
- User approval required before creating a project, consuming image-generation quota, starting production, or publishing.
- If no reliable trends are available, say so and do not invent a Top 10 list.

## Architecture and isolation
- Implement as a separate package/service with source adapters, normalized trend schema, ranking service, idea generator, story-universe store, and Telegram/UI presentation.
- Feature flags default OFF until tests pass.
- Read-only access to trend sources. No writes to current production project state.
- No dependency from render runner, character asset generation, or active projects to Trend Radar. A Trend Radar outage must not stop rendering.
- Persist trend observations and ideas with deduplication, source provenance, TTL, and rate-limit/backoff handling.
- Respect data minimization; store links and short metadata, not scraped full articles or private content.
- Do not expose secrets/tokens in logs.

## Acceptance criteria
1. Unit tests cover normalization, duplicate detection, stale data, missing metrics, score weights, and lifecycle labels.
2. Adapter tests use fixtures/mocks; CI must not depend on live third-party websites.
3. No source can create a trend record without provenance and observed_at.
4. Missing or inaccessible sources are reported honestly; no fabricated metrics.
5. Daily digest is stable, deduplicated, and contains source links and timestamps.
6. User approval is required before production or publishing actions.
7. Feature flags OFF leave existing Studio and render workflows unchanged.
8. Integration test proves Trend Radar failure cannot block a current video render.
9. No paid API, billing, R2, or paid fallback is introduced.
10. Documentation explains setup, data freshness, source limitations, and opt-in Telegram schedule.

## Delivery sequence
1. Source adapters + normalized schema + fixture tests.
2. Ranking, freshness, dedupe, and confidence.
3. Trend Radar UI and Telegram digest (feature flag OFF by default).
4. Idea generation and approval flow.
5. Story Universe and Story Director integration.
6. Character Memory, Sound Director, Cinematic QC, Performance Advisor, and Marketing Studio integrations.
7. End-to-end tests and staged enablement.

This document is a product/engineering specification only. It does not claim the feature is implemented, deployed, or live.
