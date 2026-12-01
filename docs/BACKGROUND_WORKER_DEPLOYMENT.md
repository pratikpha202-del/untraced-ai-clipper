# Background jobs and durable storage

The Streamlit web process is not a reliable place for 7–10 minute jobs: it can restart, time out, or lose its local filesystem. The repository now includes an optional Redis/RQ worker and S3-compatible artifact storage (Cloudflare R2).

## Required services

1. Redis-compatible managed service (for example, Redis Cloud or Upstash Redis).
2. Cloudflare R2 bucket and S3 API credentials.
3. A separate background worker deployment built from `Dockerfile.worker`.

## App and worker environment / Streamlit Secrets

Set the same values in the Streamlit app and worker service:

- `REDIS_URL`
- `GOOGLE_API_KEY`
- `R2_ENDPOINT_URL` (Cloudflare R2 S3 endpoint)
- `R2_BUCKET`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`

Never commit secrets or paste them into GitHub source files.

## Worker deployment

Deploy this repository as a Background Worker using `Dockerfile.worker`. Set the environment variables above. The worker runs `python worker.py` and consumes the `untraced` RQ queue.

## Job boundary

The first queued task generates the long-form script and Gemini narration, then uploads both to R2. Flow images remain a deliberate manual export/import step because no supported public Flow image-generation API has been verified in this app. A later render job can fetch those uploaded images and audio from R2 and render the MP4 in the worker.

## Important

The queue/storage modules are implemented, but no Redis or R2 service is provisioned by this repository. Until the user creates those services and adds the secrets, the web app must use its synchronous fallback and local project folders. R2 is S3-compatible; ensure the R2 bucket's CORS and access policy match the deployment.
