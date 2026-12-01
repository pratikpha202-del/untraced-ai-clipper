# UNTRACED Google Flow Connector (local runner)

This connector runs on a **desktop** with Google Chrome. It keeps Google login inside
the local Chrome profile, generates each scene through the unofficial
`@swissmarley/gflow-cli` tool, downloads the image to the project folder, and uploads
the image plus a status manifest to the configured Cloudflare R2 bucket.

It does **not** upload Google passwords, cookies, browser profiles, or session tokens.

## Requirements

- Windows, macOS, or Linux desktop (not iPhone/iPad and not Streamlit Cloud)
- Python 3.11+
- Node.js 20+
- Google Chrome
- Access to Google Flow
- The project's existing R2 settings, configured as local environment variables

## One-time setup

1. Install the upstream connector:

   ```bash
   npm install -g @swissmarley/gflow-cli
   ```

2. Sign in locally (Google login and 2FA happen in the ordinary Chrome window):

   ```bash
   gflow auth login
   gflow doctor
   ```

3. Set the existing R2 settings in the local shell. Do not commit them or send them in chat:

   - `R2_ENDPOINT_URL`
   - `R2_BUCKET`
   - `R2_ACCESS_KEY_ID`
   - `R2_SECRET_ACCESS_KEY`

4. Install this project's Python dependencies:

   ```bash
   pip install -r requirements.txt
   ```

## Run

Download the Studio project's `project.json` manifest to the desktop (the images
themselves are **not** uploaded manually), then run from the repository root:

```bash
python tools/flow_connector.py /path/to/project.json --max-scenes 1
```

The first run should be a one-scene test. After confirming the image exists locally
and the matching object exists in R2, run the full project:

```bash
python tools/flow_connector.py /path/to/project.json
```

Generated files are saved under `<project>/flow_images/`. The connector uploads:

- `projects/<project_id>/flow_images/<scene filename>`
- `projects/<project_id>/flow_connector_manifest.json`

The manifest records `status=uploaded` and the R2 `image_key` per scene. Already
uploaded scenes are skipped on later runs. Failed scenes are recorded and can be
retried by running the same command again.

## Important constraints

- This is an unofficial community tool, not a Google-supported API. Flow UI changes,
  account checks, quotas, or regional availability may interrupt it.
- The connector needs a desktop Chrome session. It cannot run inside the hosted
  Streamlit app and cannot operate Google Flow from an iPhone browser.
- R2's published free tier currently includes 10 GB-month Standard storage,
  1 million Class A operations and 10 million Class B operations monthly. Usage
  beyond those limits can be billed. Keep usage below the free allowance and do not
  enable paid billing unless you explicitly choose to. See
  https://developers.cloudflare.com/r2/pricing/
- This first connector version uploads image assets and a manifest. The Streamlit
  Studio still needs a follow-up sync step to read that manifest and populate its
  render queue; do not assume the final video workflow is connected until that is
  implemented and tested.
- Do not delete temporary R2 images until the final video is approved and publishing
  is confirmed. This connector does not delete cloud objects.

