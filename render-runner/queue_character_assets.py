"""Dispatch approved character assets to the authenticated Colab GPU queue and wait for completion."""
from __future__ import annotations

import json
import os
import sys
import time

import requests


def main() -> int:
    worker = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "").strip()
    project_id = os.environ.get("PROJECT_ID", "").strip()
    raw = os.environ.get("UNTRACED_CHARACTER_ASSET_PAYLOAD", "")
    if not worker or not token or not project_id or not raw:
        raise SystemExit("Character GPU dispatch requires Worker URL, render token, project ID and payload.")
    payload = json.loads(raw)
    qc_only = payload.get("qc_only") is True
    if qc_only and not str(payload.get("character_id") or "").strip():
        raise SystemExit("QC-only mode requires character_id and never generates replacement assets.")
    response = requests.post(
        worker + "/internal/comfyui/character/enqueue",
        headers={"Authorization": "Bearer " + token},
        json={"project_id": project_id, "payload": payload},
        timeout=(20, 90),
    )
    response.raise_for_status()
    queued = response.json()
    job_id = str(queued.get("job_id") or "")
    if not job_id:
        raise SystemExit("Character GPU queue did not return a durable job ID.")
    print(("Existing rig QC-only job queued for Colab GPU:" if qc_only else "Character assets queued for Colab GPU:"), job_id, queued.get("status"), flush=True)

    deadline = time.monotonic() + 6 * 60 * 60
    while time.monotonic() < deadline:
        status_response = requests.get(
            worker + "/internal/comfyui/character/status",
            params={"project_id": project_id},
            headers={"Authorization": "Bearer " + token},
            timeout=(15, 45),
        )
        status_response.raise_for_status()
        state = status_response.json()
        status = str(state.get("status") or "")
        print("Character GPU status:", status, "updated:", state.get("updated_at"), flush=True)
        if status == "completed":
            print("Existing rig QC-only recheck finished; no assets were generated or uploaded." if qc_only else "Character references and QC-approved rig assets checkpointed to private Drive.", flush=True)
            return 0
        if status == "failed":
            raise SystemExit("Character GPU job failed after bounded retries: " + str(state.get("error") or "unknown error"))
        time.sleep(20)
    raise SystemExit("Timed out waiting for the Colab GPU character worker; queued checkpoints remain resumable.")


if __name__ == "__main__":
    raise SystemExit(main())
