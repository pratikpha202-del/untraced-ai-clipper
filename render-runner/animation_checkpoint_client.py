"""Private D1 animation checkpoint client used by ephemeral render runners."""
import os
import requests


def persist_animation_checkpoint(project: dict, animation_project: dict | None, animation_drive_assets: dict | None) -> None:
    """Persist the authored manifest separately from the render snapshot for safe retries."""
    if not isinstance(animation_project, dict) or not animation_project.get("scenes"):
        return
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    project_id = str(project.get("project_id") or "")
    user_id = str(project.get("owner_user_id") or "")
    script_version = str(project.get("script_version") or "")
    if not worker_url or not token or not project_id or not user_id or not script_version:
        raise RuntimeError("Animation checkpoint persistence requires worker credentials and approved script version.")
    response = requests.post(
        worker_url + "/internal/animation-checkpoint",
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        json={
            "project_id": project_id, "user_id": user_id, "script_version": script_version,
            "animation_project": animation_project, "animation_drive_assets": animation_drive_assets or {},
        },
        timeout=(20, 90),
    )
    try:
        body = response.json()
    except Exception as exc:
        raise RuntimeError("UNTRACED Worker returned a non-JSON animation checkpoint response.") from exc
    if not response.ok or not body.get("ok") or body.get("status") != "ready":
        raise RuntimeError("Animation checkpoint was not saved: " + str(body.get("error") or response.status_code))
    print("Durable animation checkpoint saved: " + str(body.get("scene_count")) + " scenes.", flush=True)
