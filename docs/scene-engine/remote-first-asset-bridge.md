# Remote-first asset and animation bridge

## Goal
Use a third-party website directly only when it exposes a documented API or explicitly permits remote embedding/hotlinking. If that is unavailable, UNTRACED may download a public asset pack into the project bundle, but only after exact per-pack license and archive checks. The UNTRACED 2D engine remains the primary animation runtime.

## Capability boundaries
- A website cannot be commanded to render an animation just because its URL is known. A documented API, permitted embed/stream, or authorized browser workflow is required.
- itch.io public RSS is catalogue discovery only. It does not prove the license and does not provide a remote animation renderer.
- No login, paywall, CAPTCHA, rate-limit, CORS, or hotlink protection bypass is permitted.
- No paid APIs, hosted video inference, Flow video, or credit-based animation providers are permitted.

## Resolution order
1. Reuse an exact, license-approved, visual-QC-approved animation clip already in the project.
2. Use a provider-hosted stream/embed only if the provider explicitly permits it and the URL is usable by the render environment. Store only metadata for this path.
3. Generate movement with the UNTRACED native rig/keyframe/sprite animation engine.
4. If a suitable free animation project already exists, dispatch .blend to Blender or .sif/.sifz to Synfig when that CLI is installed. Both adapters export PNG sequences only; the engine verifies frames and normalizes them to frame_000000.png for the existing encoder.
5. If the source website cannot be used remotely, discover candidate pack pages from itch.io's public animated-CC0 RSS feed using scene keywords. RSS is discovery only; every exact pack page must pass the importer license gate.
6. Attempt public ZIP import from at most eight candidate pack pages. The importer checks the individual page, exact license, public ZIP link, archive safety, file hashes, and image validity. Only approved CC0/attribution licenses pass automatically. Unknown/custom terms are quarantined or blocked.
7. Imported bundles are stored under the project asset bundle. They still require visual-style/identity QC and explicit scene mapping before production use.
8. If no suitable source or pack passes, return a terminal blocked/asset-generation-queued state. Never substitute a still image or slideshow for animation.

## Automated CLI adapters
untraced_2d_engine.engine.render_project() dispatches existing .blend, .sif and .sifz project files to the matching adapter. A sibling <project-file>.adapter.json may set adapter_id, fps, start_frame, end_frame and timeout_seconds. Adapter calls use fixed allow-listed argument arrays, no shell, bounded timeouts, and PNG-only output. Terminal statuses include rendered, adapter_unavailable, unsupported_project, adapter_failed and timeout. Blender is installed in the Render Runner image; Synfig remains optional and is used only when installed. OpenToonz, Krita and Pencil2D remain manual handoffs until stable headless CLI/export contracts are verified.

## Storage and rights
Remote mode stores only source URL, creator, pack ID, license evidence, attribution, capability status, expiry/check time and scene mapping. Download fallback stores the licensed files plus manifest, SHA-256 hashes, dimensions, and source/license metadata in the project asset bundle. No pack is considered production-ready until visual QC and scene mapping pass. Never redistribute a downloaded pack as a standalone library unless its exact license permits it.

## Terminal workflow states
Every provider/adapter must finish with a bounded terminal status: remote_ready, downloaded_imported, adapter_unavailable, unsupported_project, adapter_failed, timeout, license_blocked, or native_engine_or_asset_generation_required. Unsupported providers must not leave a job pending indefinitely. Retries are bounded and only for transient process/network failures.
