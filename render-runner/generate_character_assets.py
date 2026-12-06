"""GitHub Actions entry point for resumable private Drive character asset generation."""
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

from character_asset_stage import generate_character_assets_for_project
from untraced_2d_engine.cloudflare_image_generator import FreeWorkersAIQuotaExceeded
from untraced_2d_engine.character_rig_qc import CharacterRigQCError


def report_event(project_id: str, user_id: str, event: str, *, quota=None, provider: str = "", character_id: str = "", qc_report=None, error: str = "") -> dict:
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not worker_url or not token:
        raise RuntimeError("Private Worker URL/token is missing; cannot persist character asset stage state.")
    payload = {"project_id": project_id, "user_id": user_id, "event": event}
    if quota is not None:
        payload["quota"] = quota
    if provider:
        payload["provider"] = provider
    if character_id:
        payload["character_id"] = character_id
    if qc_report is not None:
        payload["qc_report"] = qc_report
    if error:
        payload["error"] = str(error)[:500]
    response = requests.post(
        worker_url + "/internal/character-asset-event",
        headers={"Authorization": "Bearer " + token},
        json=payload,
        timeout=(15, 45),
    )
    try:
        body = response.json()
    except Exception as exc:
        raise RuntimeError("Character asset event endpoint returned a non-JSON response.") from exc
    if not response.ok or not body.get("ok"):
        raise RuntimeError("Could not persist character asset stage event: " + str(body.get("error") or response.status_code))
    return body


def main() -> int:
    raw = os.environ.get("UNTRACED_CHARACTER_ASSET_PAYLOAD", "")
    if not raw:
        raise SystemExit("UNTRACED_CHARACTER_ASSET_PAYLOAD is required.")
    payload = json.loads(raw)
    project = payload.get("project") or {}
    project_id = str(project.get("project_id") or "")
    user_id = str(project.get("owner_user_id") or payload.get("user_id") or "")
    if not project_id or not user_id:
        raise SystemExit("Character asset payload requires project_id and owner_user_id.")

    try:
        with tempfile.TemporaryDirectory(prefix="untraced-character-assets-") as directory:
            result = generate_character_assets_for_project(
                project, Path(directory) / "character_assets"
            )
        try:
            report_event(project_id, user_id, "completed")
        except Exception as event_error:
            print("Character assets are saved, but the live Telegram completion update failed: " + str(event_error)[:300], flush=True)
        print(json.dumps({
            "ok": True,
            "project_id": project_id,
            "status": result["status"],
            "character_count": result["character_count"],
            "generation_calls": result["generation_calls"],
            "resumed_assets": sum(int(item.get("resumed_assets", 0)) for item in result["character_packs"]),
            "reused_existing_assets": result.get("reused_existing_assets", 0),
            "storage": "private_google_drive",
            "no_paid_fallback": True,
            "scene_images_modified": False,
        }), flush=True)
        return 0
    except FreeWorkersAIQuotaExceeded as exc:
        state = report_event(project_id, user_id, "quota_exhausted", quota=exc.quota, provider=exc.provider)
        print(json.dumps({
            "ok": True,
            "project_id": project_id,
            "status": state.get("status"),
            "provider": exc.provider,
            "quota": exc.quota,
            "paid_fallback": False,
            "saved_drive_checkpoints_preserved": True,
        }), flush=True)
        return 0
    except CharacterRigQCError as exc:
        try:
            state = report_event(project_id, user_id, "qc_failed", character_id=str(exc.report.get("character_id") or ""), qc_report=exc.report, error=str(exc))
        except Exception as event_error:
            print("Could not persist visual QC manual-review state: " + str(event_error)[:300], flush=True)
            raise
        print(json.dumps({
            "ok": True,
            "project_id": project_id,
            "status": state.get("status"),
            "qc_report": exc.report,
            "saved_drive_checkpoints_preserved": True,
            "animation_blocked": True,
            "paid_fallback": False,
        }), flush=True)
        return 0
    except Exception as exc:
        try:
            report_event(project_id, user_id, "failed", error=str(exc))
        except Exception as event_error:
            print("Could not persist character asset failure state: " + str(event_error)[:300], flush=True)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
