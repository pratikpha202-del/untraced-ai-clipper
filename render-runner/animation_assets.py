"""Safe path handling for user-supplied animation asset maps."""
from pathlib import Path, PurePosixPath


def safe_asset_destination(root: Path, relative: str) -> Path:
    """Resolve a POSIX relative asset path without allowing traversal or absolute paths."""
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("Animation asset paths must be non-empty POSIX relative paths.")
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"Unsafe animation asset path: {relative}")
    if len(relative) > 240:
        raise ValueError("Animation asset path is too long.")
    destination = (root / Path(*path.parts)).resolve()
    if root.resolve() not in destination.parents:
        raise ValueError(f"Animation asset escapes the project folder: {relative}")
    return destination


def download_private_drive_character_asset(
    *,
    worker_url: str,
    token: str,
    project_id: str,
    user_id: str,
    character_id: str,
    asset_type: str,
    asset_name: str,
    expected_sha256: str,
    destination: Path,
    session,
) -> Path:
    """Restore one owner-scoped, QC-checkpointed character asset from private Drive."""
    import hashlib
    import re

    if not worker_url or not token or not project_id or not user_id or not character_id:
        raise ValueError("Private character asset download requires worker, token and project identity.")
    if asset_type not in {"reference", "rig_part", "manifest"}:
        raise ValueError("Unsupported private character asset type.")
    if not asset_name or len(asset_name) > 80 or "/" in asset_name or "\\" in asset_name:
        raise ValueError("Invalid private character asset name.")
    if not re.fullmatch(r"[a-f0-9]{64}", str(expected_sha256 or "")):
        raise ValueError("A valid SHA-256 checkpoint is required for every private character asset.")
    response = session.get(
        worker_url.rstrip("/") + "/render-character-asset",
        headers={"Authorization": "Bearer " + token, "Accept": "application/octet-stream"},
        params={
            "project_id": project_id, "user_id": user_id,
            "character_id": character_id, "asset_type": asset_type,
            "asset_name": asset_name, "purpose": "render",
        },
        timeout=(30, 180),
    )
    if not response.ok or not response.content:
        try:
            detail = str(response.json().get("error") or response.status_code)
        except Exception:
            detail = str(response.status_code)
        raise RuntimeError("Private character asset download failed: " + detail)
    content = bytes(response.content)
    actual = hashlib.sha256(content).hexdigest()
    header_hash = str(response.headers.get("x-content-sha256") or "")
    if actual != expected_sha256 or (header_hash and header_hash != actual):
        raise RuntimeError("Private character asset SHA-256 checkpoint mismatch.")
    content_type = str(response.headers.get("content-type") or "").split(";", 1)[0].lower()
    expected_type = "application/json" if asset_type == "manifest" else "image/png"
    if content_type and content_type != expected_type:
        raise RuntimeError("Private character asset MIME type does not match its checkpoint.")
    if asset_type == "manifest":
        import json
        try:
            manifest = json.loads(content.decode("utf-8"))
        except Exception as exc:
            raise RuntimeError("Private character rig manifest is not valid JSON.") from exc
        if not isinstance(manifest, dict) or manifest.get("identity_lock") is not True:
            raise RuntimeError("Private character rig manifest is missing its identity lock.")
    else:
        if not content.startswith(b"\\x89PNG\\r\\n\\x1a\\n"):
            raise RuntimeError("Private character rig image is not a PNG.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content)
    return destination
