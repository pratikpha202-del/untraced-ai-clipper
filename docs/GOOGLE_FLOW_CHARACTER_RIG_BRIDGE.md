# Google Flow character-rig bridge

The Telegram production Worker cannot call Google Flow as a public API. Flow runs in
the user's own signed-in desktop Chrome session. This bridge connects that local
image-only session to the existing UNTRACED character-asset checkpoint endpoint.

## What it does

- Reads the existing Flow project JSON export (the same project/Character Bible
  export used by the desktop Flow connector).
- Downloads each approved canonical character reference from UNTRACED private Drive.
- Creates a Flow saved character using that exact reference image plus the locked
  Character Bible description.
- Generates the 16 rig components one at a time as still images only.
- Performs conservative local neutral-background cutout and validates genuine alpha.
- Uploads each PNG immediately to the existing authenticated
  `/internal/character-asset` endpoint. The Worker stores it in the user's private
  Google Drive and records a durable checkpoint.
- Skips already-checkpointed parts on rerun; it never overwrites a different asset.

It does **not** generate video, use R2, send images to Telegram, enable billing, or
fall back to a paid provider. It does not mark a rig complete: independent rig visual
QC and the validated rig manifest remain required by the production gate.

## Requirements and limitations

- A desktop computer with Node.js 20+, Google Chrome, Python, Pillow, requests,
  and `@swissmarley/gflow-cli`.
- A signed-in Google Flow Chrome profile with image-generation access.
- The project's approved canonical references and scene-image QC checkpoints must
  already exist in private Drive.
- Flow access/credits are controlled by the user's Google account. This connector
  cannot guarantee unlimited free Flow generations; if Flow asks for payment or
  has no free allowance, stop. Do not purchase credits or switch to a paid model.
- This is a user-operated desktop bridge, not unattended Cloudflare/Telegram
  automation. It cannot run from an iPhone-only session or while the desktop is off.
- The existing independent rig visual QC still uses the configured QC provider.
  If that provider's free quota is exhausted, the uploaded PNGs remain safe
  checkpoints and the project must wait for QC; no pack is falsely marked ready.

## Setup

```bash
npm install -g @swissmarley/gflow-cli
gflow auth login
gflow doctor

python -m pip install pillow requests
```

Set the authenticated Worker URL and runner token in the local shell. Keep the token
private; never paste it into Telegram, a manifest, or a source file.

macOS/Linux:

```bash
export UNTRACED_WORKER_URL="https://YOUR-WORKER.workers.dev"
export RENDER_RUNNER_TOKEN="YOUR_EXISTING_RENDER_RUNNER_TOKEN"
export UNTRACED_USER_ID="YOUR_TELEGRAM_USER_ID"
```

Windows PowerShell:

```powershell
$env:UNTRACED_WORKER_URL="https://YOUR-WORKER.workers.dev"
$env:RENDER_RUNNER_TOKEN="YOUR_EXISTING_RENDER_RUNNER_TOKEN"
$env:UNTRACED_USER_ID="YOUR_TELEGRAM_USER_ID"
```

Use the current project's Flow JSON export as the input. The export must contain
`project_id` and either `character_bible.characters`,
`production.character_bible.characters`, or a top-level `characters` array. Each
character needs an `id` and visual identity fields (description, face, hair, outfit,
palette, etc.). The owner ID can be supplied through `UNTRACED_USER_ID`.

## Safe first run

Start with one part only:

```bash
python tools/flow_rig_connector.py ./project.json --max-parts 1
```

If that succeeds, continue with the same command without `--max-parts`:

```bash
python tools/flow_rig_connector.py ./project.json
```

The connector is resumable. A repeated run queries the private Drive checkpoint for
each part and skips files already saved. Check progress in the existing UNTRACED
project status. The final rig still needs independent visual QC and manifest approval.
