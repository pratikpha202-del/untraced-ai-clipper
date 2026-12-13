# UNTRACED Reel Swapper

Independent Telegram-triggered CPU pipeline. It reuses the repository's
`untraced_2d_engine.rig_assembler`, `two_bone_ik` data contract,
`rhubarb_lipsync`-compatible rig states and `engine.render_project`.
No media, voice samples or credentials are committed.

## Limits (read before enabling)

- GitHub Actions is metered and bounded, not unlimited or guaranteed free.
- A private 16-part transparent PNG character rig is required in R2. Upload each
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
Before production use, copy the already-approved existing part PNGs to the matching
private R2 character prefix, then generate/approve only the missing parts. The
current runner deliberately fails closed unless all 16 required part PNGs are
present in R2; automated Google Drive-to-R2 migration and missing-part generation
are not included yet. The 41 backgrounds remain untouched in Drive.

## GitHub Actions secrets

Required: `TELEGRAM_BOT_TOKEN`, `R2_ENDPOINT_URL`, `R2_BUCKET`,
`R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`.

The existing Cloudflare Worker must have `GITHUB_ACTIONS_TOKEN` with Actions:
write. Optional Worker vars: `GITHUB_REPOSITORY`, `GITHUB_WORKFLOW_REF`.

Optional GitHub Actions variables: `PIPER_BIN`, `PIPER_MR_MODEL`.

## Private R2 object keys

- `reels-swapper/voice/<telegram-chat-id>/pratik_sample.wav`
- `reels-swapper/character/<dress>/<required-rig-part>.png`
- Optional mouth art: `mouth_closed.png`, `mouth_half.png`, `mouth_open.png`

R2 encrypts objects at rest. Restrict bucket access to the Actions credentials.
Do not put voice samples or portrait files in this public repository.

## Telegram usage

- Send `/setcharacter` to the bot, then reply to that message with your portrait photo; alternatively send the photo with caption `/setcharacter`. The bot accepts JPG, PNG or WEBP up to 15 MB, only in the Admin private chat, and stores the reference in the existing private Google Drive folder via `/connectdrive` OAuth. It records the image as `CHAR_01` master reference and never commits the photo to GitHub. This command saves the reference only; it does not generate the 16 rig parts yet.
1. Send a 15–30 second voice note; reply to it with `/setvoice`.
2. Send a video with caption `/swap dress=default lang=mr`.
3. Hindi/English: `/swap lang=hi` or `/swap lang=en`.
4. Optional custom dialogue: `/swap text=Your dialogue here`.

Only the existing Admin allow-list can use these commands. No social publishing
is triggered.
