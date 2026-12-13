"""GitHub Actions entry point for pre-scene canonical character references."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests

from character_asset_stage import generate_character_references_for_project
from untraced_2d_engine.cloudflare_image_generator import FreeWorkersAIQuotaExceeded


def report(project_id: str, user_id: str, event: str, error: str = "", quota=None, provider: str = "") -> None:
    worker = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not worker or not token:
        raise RuntimeError("Private Worker URL/token is missing.")
    response = requests.post(
        worker + "/internal/character-asset-event",
        headers={"Authorization": "Bearer " + token},
        json={
            "project_id": project_id, "user_id": user_id, "event": event,
            "error": error[:500], "quota": quota or {}, "provider": provider,
        },
        timeout=(15, 45),
    )
    body = response.json()
    if not response.ok or not body.get("ok"):
        raise RuntimeError("Could not persist reference-stage event: " + str(body.get("error") or response.status_code))


def main() -> int:
    raw = os.environ.get("UNTRACED_CHARACTER_REFERENCE_PAYLOAD", "")
    if not raw:
        raise SystemExit("UNTRACED_CHARACTER_REFERENCE_PAYLOAD is required.")
    payload = json.loads(raw)
    project = payload.get("project") or {}
    project_id = str(project.get("project_id") or "")
    user_id = str(project.get("owner_user_id") or "")
    if not project_id or not user_id:
        raise SystemExit("Reference payload requires project_id and owner_user_id.")
    try:
        with tempfile.TemporaryDirectory(prefix="untraced-character-references-") as directory:
            result = generate_character_references_for_project(project, Path(directory) / "references")
        if result["status"] not in ("references_ready", "no_named_characters"):
            raise RuntimeError("Canonical character references did not reach a ready state.")
        report(project_id, user_id, "references_completed")
        report(project_id, user_id, "completed")
        print(json.dumps({
            "ok": True, "project_id": project_id, "status": result["status"],
            "character_count": result["character_count"],
            "generation_calls": result["generation_calls"],
            "storage": "private_google_drive", "rig_parts_generated": result.get("rig_parts_generated", 0),
            "rig_provider_mode": result.get("rig_provider_mode", "cpu_procedural"),
            "paid_fallback": False,
        }), flush=True)
        return 0
    except FreeWorkersAIQuotaExceeded as exc:
        report(project_id, user_id, "references_quota_exhausted",
               str(exc), quota=exc.quota, provider=exc.provider)
        report(project_id, user_id, "failed", str(exc))
        print(json.dumps({
            "ok": True, "project_id": project_id,
            "status": "paused_daily_neuron_limit",
            "provider": exc.provider, "quota": exc.quota,
            "paid_fallback": False, "saved_drive_checkpoints_preserved": True,
        }), flush=True)
        return 0
    except Exception as exc:
        try:
            report(project_id, user_id, "references_failed", str(exc))
            report(project_id, user_id, "failed", str(exc))
        except Exception as event_error:
            print("Could not persist reference-stage failure: " + str(event_error)[:300], flush=True)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
