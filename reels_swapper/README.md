# UNTRACED Reel Swapper

Independent Telegram-triggered CPU pipeline. It reuses the repository's
`untraced_2d_engine.rig_assembler`, `two_bone_ik` data contract,
`rhubarb_lipsync`-compatible rig states and `engine.render_project`.
No media, voice samples or credentials are committed.

## Limits (read before enabling)

- GitHub Actions is metered and bounded, not unlimited or guaranteed free.
- A private 16-part transparent PNG character rig is required by the current runner. The requested Google Drive-only runtime migration is still pending. Upload each
  filename listed by `untraced_2d_engine.rig_authoring.DEFAULT_REQUIRED_RIG_PARTS`
  under `reels-swapper/character/<dress>/`. This module does not fabricate a
  likeness; source portrait artwork must be prepared and approved separately.
- Optional lip-sync art: `mouth_closed.png`, `mouth_half.png`,
  `mouth_open.png`. Without at least two states, the engine skips lip-sync.
- Background cleanup uses MediaPipe segmentation, a temporal median plate and
  OpenCV inpainting. It assumes a mostly static camera; arbitrary moving
  backgrounds, severe occlusion and moving camera shots cannot be reconstructed
  perfectly.
- Pose landmarks drive approximate root/head/upper-arm keyframes. It is not a
  full 3D depth/occlusion solver. Inspect output before publishing.
- Marathi prefers local Piper only when Actions variables `PIPER_BIN` and
  `PIPER_MR_MODEL` point to a valid executable and Marathi model. Otherwise
  Edge-TTS uses `mr-IN-AarohiNeural`; Edge-TTS is a remote service, not local
  CPU inference.
- Hindi/English use XTTS-v2 CPU with the private /setvoice sample. First run
  downloads large model files and may take considerably longer than 1–2 minutes.


## Existing UNTRACED Drive assets — migration gate

The existing private Drive rig checkpoints are not modified by this PR. The last
recorded asset inventory was incomplete (CHAR_01: 5/16 parts; CHAR_02 and CHAR_03:
0/16; 41 background assets preserved). Do not recreate or overwrite those files.
Do not copy legacy CHAR_01 parts into the new avatar. Generate and approve the new CHAR_PRATIK rig independently after the reference photo is supplied. The current R2-based runner cannot yet read the Google Drive rig folder. The
current runner deliberately fails closed unless all 16 required part PNGs are
present in R2; automated Google Drive-to-R2 migration and missing-part generation
are not included yet. The 41 backgrounds remain untouched in Drive.

## Runtime storage migration status

The requested production storage target is private Google Drive only. This PR still has R2 references in its Python runtime and workflow, so it is not ready for a user-facing `/swap` command. Do not create or configure R2 secrets. Before enabling the command, replace the runner's storage adapter and workflow with a secure Drive bridge to the existing encrypted OAuth token in the Worker database, then test upload/download and full rendering.

## Current workflow secrets

The existing draft runner still references legacy R2 secrets. They are not to be configured; the workflow must be migrated to Google Drive before use.

The existing Cloudflare Worker must have `GITHUB_ACTIONS_TOKEN` with Actions:
write. Optional Worker vars: `GITHUB_REPOSITORY`, `GITHUB_WORKFLOW_REF`.

Optional GitHub Actions variables: `PIPER_BIN`, `PIPER_MR_MODEL`.

## Private Google Drive layout

- `UNTRACED_PRIVATE_STORAGE/CHAR_PRATIK/` — separate avatar reference and future rig assets.
- Legacy `CHAR_01`, `CHAR_02`, `CHAR_03` and saved backgrounds remain untouched.
- Voice samples must also remain private and must never be committed to this repository.

The current `/setcharacter` Worker intake writes the reference to the dedicated `CHAR_PRATIK` Drive folder. The Actions rendering runtime still needs the secure Drive bridge before it can consume these assets.

## Telegram usage

- Send your portrait photo first, then reply to that photo with `/setcharacter`; alternatively send the photo with caption `/setcharacter`. The bot accepts JPG, PNG or WEBP up to 15 MB, only in the Admin private chat, and stores the reference in `UNTRACED_PRIVATE_STORAGE/CHAR_PRATIK` via `/connectdrive` OAuth. It records the image as the separate `CHAR_PRATIK` master reference and never commits the photo to GitHub. This command saves the reference only; it does not generate the 16 rig parts yet.
1. After the command is deployed, send your portrait with caption `/setcharacter` (or reply to the portrait with `/setcharacter`). It saves a private reference only; rig generation is a separate step.
2. Do not use `/setvoice` or `/swap` yet. The Google Drive-only runner migration and real-video validation are not complete.

Only the existing Admin allow-list can use these commands. No social publishing
is triggered.
