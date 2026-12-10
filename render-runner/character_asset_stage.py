"""Resumable automatic character reference/rig generation with private Drive checkpoints.

This stage never sends scene or character images to Telegram. Each validated PNG is
checkpointed to the owner's private Google Drive immediately, so a retry restores
saved files and generates only missing assets.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import requests

from untraced_2d_engine.character_auto_generation import generate_character_asset_packs_from_bible
from untraced_2d_engine.character_reference_generation import generate_character_references_from_bible
from untraced_2d_engine.cloudflare_image_generator import CloudflareWorkersAIImageGenerator
from services.comfyui_image_forge import ComfyUIImageForge, LocalImageForgeError
from services.local_vlm_character_rig_qc import QwenCharacterRigQC  # legacy explicit QC-only command; not used by generation


class CharacterAssetStageError(RuntimeError):
    """Character generation cannot safely start or finish."""


def private_worker_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
        "sec-ch-ua": '"Chromium";v="131", "Google Chrome";v="131", "Not_A Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Linux"',
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
    }


class PrivateCharacterAssetStore:
    def __init__(self, worker_url: str, token: str, *, session: Any = requests) -> None:
        self.worker_url = worker_url.rstrip("/")
        self.token = token
        self.session = session
        if not self.worker_url or not self.token:
            raise CharacterAssetStageError("Private Worker URL and render token are required.")

    def upload(self, project_id: str, user_id: str, character_id: str,
               asset_type: str, asset_name: str, path: Path, sha256: str) -> dict[str, Any]:
        mime = "application/json" if asset_type == "manifest" else "image/png"
        with path.open("rb") as stream:
            response = self.session.post(
                self.worker_url + "/internal/character-asset",
                headers=private_worker_headers(self.token),
                data={
                    "project_id": project_id, "user_id": user_id,
                    "character_id": character_id, "asset_type": asset_type,
                    "asset_name": asset_name, "sha256": sha256,
                },
                files={"file": (path.name, stream, mime)},
                timeout=(30, 180),
            )
        try:
            body = response.json()
        except Exception as exc:
            raise CharacterAssetStageError("Private Drive asset upload returned a non-JSON response.") from exc
        if not response.ok or not body.get("ok"):
            raise CharacterAssetStageError(
                "Private Drive character asset checkpoint failed: " +
                str(body.get("error") or response.status_code)
            )
        return body

    def download(self, project_id: str, user_id: str, character_id: str,
                 asset_type: str, asset_name: str) -> bytes:
        response = self.session.get(
            self.worker_url + "/render-character-asset",
            headers=private_worker_headers(self.token),
            params={
                "project_id": project_id, "user_id": user_id,
                "character_id": character_id, "asset_type": asset_type,
                "asset_name": asset_name,
            },
            timeout=(30, 180),
        )
        if not response.ok or not response.content:
            detail = ""
            try:
                detail = str(response.json().get("error") or "")
            except Exception:
                pass
            raise CharacterAssetStageError(
                "Saved private Drive character asset could not be restored: " +
                (detail or str(response.status_code))
            )
        return bytes(response.content)


def resolve_shared_character_assets(project_id: str, user_id: str, worker_url: str, token: str, *, session: Any = requests) -> dict[str, Any]:
    """Resolve same-owner, identity-matched private Drive character checkpoints."""
    response = session.post(
        worker_url.rstrip("/") + "/internal/character-library/resolve",
        headers=private_worker_headers(token),
        json={"project_id": project_id, "user_id": user_id},
        timeout=(15, 60),
    )
    try:
        body = response.json()
    except Exception as exc:
        raise CharacterAssetStageError("Character Library resolver returned a non-JSON response.") from exc
    if not response.ok or not body.get("ok"):
        raise CharacterAssetStageError("Private Character Library lookup failed: " + str(body.get("error") or response.status_code))
    return body


def _build_image_generator(*, worker_url: str, token: str, project_id: str, user_id: str, session: Any) -> Any:
    """Select the explicitly configured image backend; never silently fall back."""
    mode = os.environ.get("UNTRACED_IMAGE_FORGE_MODE", "cloudflare_workers_ai").strip().lower()
    if mode in {"local_comfyui", "comfyui"}:
        required = {
            "UNTRACED_COMFYUI_URL": os.environ.get("UNTRACED_COMFYUI_URL", "").strip(),
            "UNTRACED_COMFYUI_WORKFLOW": os.environ.get("UNTRACED_COMFYUI_WORKFLOW", "").strip(),
            "UNTRACED_COMFYUI_INPUT_DIR": os.environ.get("UNTRACED_COMFYUI_INPUT_DIR", "").strip(),
            "UNTRACED_COMFYUI_CACHE_DIR": os.environ.get("UNTRACED_COMFYUI_CACHE_DIR", "").strip(),
            "UNTRACED_COMFYUI_NODE_IDS": os.environ.get("UNTRACED_COMFYUI_NODE_IDS", "").strip(),
            "UNTRACED_COMFYUI_OUTPUT_NODE": os.environ.get("UNTRACED_COMFYUI_OUTPUT_NODE", "").strip(),
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            raise CharacterAssetStageError(
                "Local ComfyUI image forge is selected but configuration is incomplete: " + ", ".join(missing)
            )
        try:
            node_ids = json.loads(required["UNTRACED_COMFYUI_NODE_IDS"])
        except json.JSONDecodeError as exc:
            raise CharacterAssetStageError("UNTRACED_COMFYUI_NODE_IDS must be valid JSON.") from exc
        if not isinstance(node_ids, dict):
            raise CharacterAssetStageError("UNTRACED_COMFYUI_NODE_IDS must be a JSON object.")
        try:
            return ComfyUIImageForge(
                server_url=required["UNTRACED_COMFYUI_URL"],
                workflow_file=required["UNTRACED_COMFYUI_WORKFLOW"],
                input_dir=required["UNTRACED_COMFYUI_INPUT_DIR"],
                cache_dir=required["UNTRACED_COMFYUI_CACHE_DIR"],
                node_ids={str(key): str(value) for key, value in node_ids.items()},
                output_node_id=required["UNTRACED_COMFYUI_OUTPUT_NODE"],
            )
        except LocalImageForgeError as exc:
            raise CharacterAssetStageError("Local ComfyUI image forge configuration failed: " + str(exc)) from exc
    if mode in {"cloudflare_workers_ai", "workers_ai"}:
        return CloudflareWorkersAIImageGenerator(
            worker_url=worker_url, token=token, project_id=project_id,
            user_id=user_id, session=session,
        )
    raise CharacterAssetStageError(
        "Unsupported UNTRACED_IMAGE_FORGE_MODE. Use local_comfyui or cloudflare_workers_ai."
    )


def generate_character_assets_for_project(
    project: dict[str, Any],
    output_dir: str | Path,
    *,
    session: Any = requests,
    worker_url: str | None = None,
    token: str | None = None,
    qc_supervisor: Any | None = None,
) -> dict[str, Any]:
    """Generate or resume dynamic Character Bible rig packs without visual-QC gating."""
    if not isinstance(project, dict) or project.get("script", {}).get("status") != "approved":
        raise CharacterAssetStageError("Only an approved script can start character asset generation.")
    production = project.get("production") or {}
    bible = production.get("character_bible")
    if not isinstance(bible, dict) or not isinstance(bible.get("characters"), list) or not bible["characters"]:
        raise CharacterAssetStageError("A saved non-empty Character Bible is required.")
    try:
        declared_character_count = int(bible.get("character_count", len(bible["characters"])))
    except (TypeError, ValueError) as exc:
        raise CharacterAssetStageError("Character Bible character_count must be an integer.") from exc
    if declared_character_count != len(bible["characters"]):
        raise CharacterAssetStageError("Character Bible character_count does not match its unique character list.")
    scenes = production.get("scenes") or []
    if not scenes or any(
        not scene.get("drive_file_id") or (scene.get("qc") or {}).get("status") != "passed"
        for scene in scenes
    ):
        raise CharacterAssetStageError(
            "Character asset generation waits until every existing scene image has passed QC in private Drive."
        )
    image_qc = (project.get("images") or {}).get("qc") or {}
    if image_qc.get("status") != "passed":
        raise CharacterAssetStageError("Project-wide scene image QC must be passed before character asset generation.")

    project_id = str(project.get("project_id") or "")
    user_id = str(project.get("owner_user_id") or "")
    worker = (worker_url or os.environ.get("UNTRACED_WORKER_URL", "")).rstrip("/")
    runner_token = token or os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not project_id or not user_id:
        raise CharacterAssetStageError("Project ID and owner user ID are required.")
    store = PrivateCharacterAssetStore(worker, runner_token, session=session)
    generator = _build_image_generator(
        worker_url=worker, token=runner_token, project_id=project_id,
        user_id=user_id, session=session,
    )
    existing = production.get("character_assets") or {}
    already_ready = all(
        (existing.get(str(item.get("character_id") or item.get("id") or "")) or {}).get("status") == "ready"
        for item in bible["characters"]
    )
    library_result = ({"character_assets": existing, "reused_characters": 0, "reused_complete_rigs": 0}
                      if already_ready else resolve_shared_character_assets(
                          project_id, user_id, worker, runner_token, session=session
                      ))
    existing = library_result.get("character_assets") or existing
    production["character_assets"] = existing
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)

    def load_asset(character_id: str, asset_type: str, asset_name: str) -> bytes:
        return store.download(project_id, user_id, character_id, asset_type, asset_name)

    def save_asset(character_id: str, asset_type: str, asset_name: str, path: Path, info: dict[str, Any]) -> None:
        store.upload(
            project_id, user_id, character_id, asset_type, asset_name,
            path, str(info["sha256"])
        )

    result = generate_character_asset_packs_from_bible(
        bible, root, image_generator=generator, existing_assets=existing,
        asset_loader=load_asset, on_asset=save_asset,
    )
    if any(not item.get("qc", {}).get("complete") for item in result["character_packs"]):
        raise CharacterAssetStageError("At least one generated character rig pack failed structural validation.")
    return {
        **result,
        "project_id": project_id,
        "status": "ready_for_animation_authoring",
        "storage": "private_google_drive",
        "existing_scene_images_modified": False,
        "images_sent_to_telegram": False,
        "paid_services_allowed": False,
        "character_library_reused": library_result.get("reused_characters", 0),
        "complete_rigs_reused": library_result.get("reused_complete_rigs", 0),
    }


def generate_character_references_for_project(
    project: dict[str, Any],
    output_dir: str | Path,
    *,
    session: Any = requests,
    worker_url: str | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    """Generate and privately checkpoint canonical references before Scene Agent runs.

    Unlike the rig-pack stage, this stage intentionally does not require scene images:
    the references are inputs to scene-image generation. It never creates rig parts.
    """
    if not isinstance(project, dict) or project.get("script", {}).get("status") != "approved":
        raise CharacterAssetStageError("Only an approved script can start character reference generation.")
    production = project.get("production") or {}
    bible = production.get("character_bible")
    if not isinstance(bible, dict) or not isinstance(bible.get("characters"), list) or not bible["characters"]:
        raise CharacterAssetStageError("A saved non-empty Character Bible is required.")
    try:
        declared_count = int(bible.get("character_count", len(bible["characters"])))
    except (TypeError, ValueError) as exc:
        raise CharacterAssetStageError("Character Bible character_count must be an integer.") from exc
    if declared_count != len(bible["characters"]):
        raise CharacterAssetStageError("Character Bible character_count does not match its unique character list.")

    project_id = str(project.get("project_id") or "")
    user_id = str(project.get("owner_user_id") or "")
    worker = (worker_url or os.environ.get("UNTRACED_WORKER_URL", "")).rstrip("/")
    runner_token = token or os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not project_id or not user_id:
        raise CharacterAssetStageError("Project ID and owner user ID are required.")
    store = PrivateCharacterAssetStore(worker, runner_token, session=session)
    generator = _build_image_generator(
        worker_url=worker, token=runner_token, project_id=project_id,
        user_id=user_id, session=session,
    )
    existing = production.get("character_assets") or {}
    library_result = resolve_shared_character_assets(project_id, user_id, worker, runner_token, session=session)
    existing = library_result.get("character_assets") or existing
    production["character_assets"] = existing

    def load_asset(character_id: str, asset_type: str, asset_name: str) -> bytes:
        return store.download(project_id, user_id, character_id, asset_type, asset_name)

    def save_asset(character_id: str, asset_type: str, asset_name: str, path: Path, info: dict[str, Any]) -> None:
        store.upload(project_id, user_id, character_id, asset_type, asset_name, path, str(info["sha256"]))

    result = generate_character_references_from_bible(
        bible, output_dir, image_generator=generator, existing_assets=existing,
        asset_loader=load_asset, on_asset=save_asset,
    )
    if result["status"] == "ready" and len(result["character_references"]) != declared_count:
        raise CharacterAssetStageError("Not every Character Bible entry has a saved canonical reference.")
    return {
        **result,
        "project_id": project_id,
        "status": "references_ready" if result["status"] == "ready" else result["status"],
        "storage": "private_google_drive",
        "scene_images_required": False,
        "rig_parts_generated": 0,
        "paid_services_allowed": False,
        "character_library_reused": library_result.get("reused_characters", 0),
    }


def recheck_existing_character_rig_for_project(
    project: dict[str, Any],
    character_id: str,
    output_dir: str | Path,
    *,
    session: Any = requests,
    worker_url: str | None = None,
    token: str | None = None,
    qc_supervisor: Any | None = None,
) -> dict[str, Any]:
    """Run visual QC against existing private-Drive rig checkpoints without generating or uploading assets."""
    from untraced_2d_engine.character_asset_pipeline import (
        REQUIRED_CHARACTER_ASSET_PARTS, validate_character_asset_pack,
    )
    from untraced_2d_engine.character_auto_generation import _profiles_from_saved_character_bible
    from untraced_2d_engine.rig_assembler import build_character_rig_layout
    from untraced_2d_engine.character_rig_preflight import run_character_rig_structural_preflight

    if not isinstance(project, dict) or project.get("script", {}).get("status") != "approved":
        raise CharacterAssetStageError("QC-only recheck requires an approved project.")
    production = project.get("production") or {}
    bible = production.get("character_bible") or {}
    try:
        profiles = _profiles_from_saved_character_bible(bible)
    except Exception as exc:
        raise CharacterAssetStageError("QC-only recheck cannot adapt the saved Character Bible: " + str(exc)) from exc
    profile = next((item for item in profiles if str(item.get("character_id") or "") == character_id), None)
    if not isinstance(profile, dict) or profile.get("identity_lock") is not True:
        raise CharacterAssetStageError("QC-only recheck requires the saved identity-locked Character Bible profile.")
    pack = (production.get("character_assets") or {}).get(character_id)
    if not isinstance(pack, dict) or pack.get("status") not in {"manual_review", "in_progress"}:
        raise CharacterAssetStageError("QC-only recheck is limited to an existing non-ready rig pack.")
    project_id = str(project.get("project_id") or "")
    user_id = str(project.get("owner_user_id") or "")
    worker = (worker_url or os.environ.get("UNTRACED_WORKER_URL", "")).rstrip("/")
    runner_token = token or os.environ.get("RENDER_RUNNER_TOKEN", "")
    store = PrivateCharacterAssetStore(worker, runner_token, session=session)
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)

    def restore(record: dict[str, Any], asset_type: str, asset_name: str, destination: Path) -> None:
        if not isinstance(record, dict) or not record.get("drive_file_id"):
            raise CharacterAssetStageError("QC-only recheck stopped: an existing Drive checkpoint is missing.")
        expected = str(record.get("sha256") or "")
        data = store.download(project_id, user_id, character_id, asset_type, asset_name)
        actual = hashlib.sha256(data).hexdigest()
        if not expected or actual != expected:
            raise CharacterAssetStageError("QC-only recheck stopped: SHA-256 checkpoint mismatch for " + asset_name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    if not project_id or not user_id:
        raise CharacterAssetStageError("QC-only recheck requires project and owner identity.")
    reference_path = root / "character_reference.png"
    restore(pack.get("reference") or {}, "reference", "character_reference", reference_path)
    rig_records = pack.get("rig_parts") or {}
    for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
        restore(rig_records.get(part_id) or {}, "rig_part", part_id, root / (part_id + ".png"))
    manifest_path = root / "manifest.json"
    restore(pack.get("manifest") or {}, "manifest", "character_asset_manifest", manifest_path)

    structural = validate_character_asset_pack(manifest_path, root)
    if structural.get("character_id") != character_id or structural.get("assets_checked") != len(REQUIRED_CHARACTER_ASSET_PARTS):
        raise CharacterAssetStageError("Existing rig manifest does not match the requested character.")
    rig_layout = build_character_rig_layout(character_id, root)
    preflight = run_character_rig_structural_preflight(character_id, reference_path, root)
    supervisor = qc_supervisor or QwenCharacterRigQC()
    report = supervisor(
        profile=profile, reference_path=reference_path, asset_root=root, rig_layout=rig_layout,
    )
    if not isinstance(report, dict):
        raise CharacterAssetStageError("Local visual QC returned no structured report.")
    checks = report.get("checks") if isinstance(report.get("checks"), dict) else {}
    required = QwenCharacterRigQC.REQUIRED_CHECKS
    # Structural preflight is an independent hard gate. A clean visual report
    # must never override malformed, missing, or failed rig structure.
    structural_passed = isinstance(preflight, dict) and preflight.get("status") == "passed"
    passed = (
        structural_passed
        and report.get("status") == "pass"
        and float(report.get("confidence") or 0) >= 0.85
        and all(checks.get(name) == "pass" for name in required)
        and isinstance(report.get("defects"), list) and not report.get("defects")
        and isinstance(report.get("correction_instructions"), list) and not report.get("correction_instructions")
    )
    return {
        **report,
        "status": "passed" if passed else "manual_review",
        "character_id": character_id,
        "structural_preflight": preflight,
        "assets_restored": len(REQUIRED_CHARACTER_ASSET_PARTS) + 2,
        "storage": "private_google_drive",
        "qc_only": True,
        "assets_generated": 0,
        "assets_uploaded": 0,
        "existing_scene_images_modified": False,
        "paid_services_allowed": False,
    }
