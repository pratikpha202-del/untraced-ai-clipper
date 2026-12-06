# Remote-first asset and animation bridge

## Goal
Avoid copying third-party asset packs into UNTRACED storage. The default mode is remote-first: discover on the original provider, verify rights and remote-use permissions, then use a provider-hosted preview/embed/stream only when the provider explicitly supports it. The UNTRACED 2D engine remains responsible for scene timing, compositing, camera, dialogue, and motion unless a provider exposes a documented render API.

## Important technical boundary
A website cannot be commanded to generate or play an animation merely because UNTRACED knows its URL. A provider must expose a documented API, a permitted embed/hotlink mechanism, or an authorized browser workflow. CORS, hotlink protection, expiring signed URLs, login walls, and terms of service are real constraints. UNTRACED must not bypass them.

## Available remote capabilities
- itch.io offers public RSS feeds for catalogue discovery. Its documented API is authenticated and includes account/ownership/upload-download operations; it is not a general-purpose remote animation renderer. Do not mistake an RSS result or API metadata record for a streamable animation.
- Tiddybub's public Git repository can supply repository metadata and provenance files; raw file hosting is not automatically a permitted production streaming endpoint.
- SpriteCanvas, OpenGameArt, Kenney, CraftPix, GameArt2D, Freepik, Vecteezy, Noraneko and Uncle Mugen are registered as page handoff candidates unless a documented provider capability is verified. Do not invent APIs or assume embedding is allowed.

## Runtime policy
1. Detect the missing scene asset or motion requirement.
2. Query provider capability registry.
3. Discover public catalogue metadata using documented endpoints only.
4. Inspect the exact asset page, creator, license, attribution and AI/commercial-use terms.
5. Probe remote embed/stream only when explicitly allowed by provider policy and browser/network rules.
6. If a permitted remote stream exists, reference its original URL with expiry/revalidation metadata; do not copy its bytes into project storage.
7. If remote use is unavailable, discover candidate pages from the public itch.io CC0 animation RSS feed using scene keywords. RSS is discovery only, not proof of a license.
8. Attempt public ZIP import from at most eight exact candidate pack pages. The importer checks the individual page license, public ZIP link, archive safety, file hashes and image validity. Only CC0/approved attribution licenses pass; unknown/custom terms remain blocked or quarantined.
9. Imported packs enter the local project asset bundle and must still pass visual-style/identity QC and explicit scene mapping before production use.
10. If no pack passes, use the UNTRACED native engine or queue only a zero-credit still-image task. Block the scene if neither route meets quality and rights checks. Never substitute a still image or slideshow.

Persist only compact metadata: source/asset URL, creator, pack identifier, license evidence, attribution, capability status, expiry/check time and scene mapping. Do not persist third-party image/video bytes. User-authorized API credentials must be least-privilege secrets and never appear in manifests or logs.

## itch.io implementation boundary
The public RSS feed can discover new asset pages. The OAuth API can access scoped account metadata and upload/download operations after explicit user authorization. Since those upload endpoints transfer files, they are disabled in this no-download mode. No remote render/animation endpoint is documented, so the engine must not claim to execute animation on itch.io.

## Automated local animation adapters
The owned engine dispatches existing `.blend`, `.sif` and `.sifz` project files to installed Blender or Synfig CLI adapters. Both export PNG sequences only; the engine validates non-empty frames and normalizes names to its own `frame_000000.png` contract so the standard encoder can consume them. Tool absence, unsupported project types, nonzero exit, missing frames and timeouts return terminal statuses rather than indefinite pending jobs. OpenToonz, Krita and Pencil2D remain manual handoffs until their headless CLI/export contracts are verified.

A `.adapter.json` sidecar may set `adapter_id`, `fps`, `start_frame`, `end_frame` and `timeout_seconds`. Never place credentials in the sidecar.

## No-pending-workflow requirement
The pipeline must not leave a production job waiting indefinitely on an unsupported provider. Each adapter returns one terminal result: remote_ready, user_handoff_required, native_engine_fallback, license_blocked, or unsupported. A bounded timeout and retry budget is mandatory; unsupported sources terminate cleanly and route to the native engine or a clear blocked status. This is a job-state contract, not a promise that every third-party service will always be available.
