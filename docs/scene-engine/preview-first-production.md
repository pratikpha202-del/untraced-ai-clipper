# Preview-first production mode

UNTRACED temporarily defers **visual** scene-image and character-rig QC so the first complete episode can reach a private preview. It does not mark visual QC as passed.

## Pipeline

1. Approved script and Character Bible.
2. Canonical character references and scene prompts.
3. Scene images: validate file signature, decodable dimensions, and checkpoint to private Drive; store visual QC as `deferred`.
4. Character rig: validate PNG alpha, manifest schema, required parts, hashes, hierarchy, and IK chains; keep visual QC deferred/skipped, never passed.
5. Owned 2D scene authoring and animation, voice/audio, and FFmpeg render.
6. Run technical MP4 integrity checks and deliver private Telegram previews.
7. Publishing stays blocked until scene-image and character-rig visual QC reports are genuinely `passed`, plus the user's approval.

No slideshow fallback or paid provider is enabled by this mode. Structural checks are not a substitute for identity, anatomy, outfit, scene-match, or temporal visual review.

## Re-enable visual QC

The Cloudflare Telegram Worker defaults to preview-first mode. Set Worker variable `PREVIEW_FIRST_QC_DEFERRED=false` to restore independent scene-image visual QC for subsequent image-generation runs. Already-deferred scene images will need a dedicated QC-only recheck before publishing. Character-rig visual QC can be run later through the existing QC-only recheck workflow. Do not change deferred records to passed manually; only verified QC reports may do that.

This is a temporary production bridge, not a permanent removal of the QC system.
