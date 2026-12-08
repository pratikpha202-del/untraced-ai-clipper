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
from services.comfyui_character_rig_qc import ComfyUICharacterRigQC, LocalCharacterRigQCError
from untraced_2d_engine.character_rig_qc import CloudflareCharacterRigQC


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


def _build_qc_supervisor(*, worker_url: str, token: str, project_id: str, user_id: str, session: Any) -> Any:
    """Use a local vision model with local image generation; never mix quota modes silently."""
    mode = os.environ.get("UNTRACED_IMAGE_FORGE_MODE", "cloudflare_workers_ai").strip().lower()
    if mode in {"local_comfyui", "comfyui"}:
        required = {
            "UNTRACED_COMFYUI_URL": os.environ.get("UNTRACED_COMFYUI_URL", "").strip(),
            "UNTRACED_COMFYUI_QC_WORKFLOW": os.environ.get("UNTRACED_COMFYUI_QC_WORKFLOW", "").strip(),
            "UNTRACED_COMFYUI_QC_NODE_IDS": os.environ.get("UNTRACED_COMFYUI_QC_NODE_IDS", "").strip(),
            "UNTRACED_COMFYUI_QC_OUTPUT_NODE": os.environ.get("UNTRACED_COMFYUI_QC_OUTPUT_NODE", "").strip(),
            "UNTRACED_COMFYUI_INPUT_DIR": os.environ.get("UNTRACED_COMFYUI_INPUT_DIR", "").strip(),
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            raise CharacterAssetStageError(
                "Local ComfyUI mode requires local vision QC configuration: " + ", ".join(missing)
            )
        try:
            node_ids = json.loads(required["UNTRACED_COMFYUI_QC_NODE_IDS"])
        except json.JSONDecodeError as exc:
            raise CharacterAssetStageError("UNTRACED_COMFYUI_QC_NODE_IDS must be valid JSON.") from exc
        if not isinstance(node_ids, dict):
            raise CharacterAssetStageError("UNTRACED_COMFYUI_QC_NODE_IDS must be a JSON object.")
        try:
            return ComfyUICharacterRigQC(
                server_url=required["UNTRACED_COMFYUI_URL"],
                workflow_file=required["UNTRACED_COMFYUI_QC_WORKFLOW"],
                input_dir=required["UNTRACED_COMFYUI_INPUT_DIR"],
                node_ids={str(key): str(value) for key, value in node_ids.items()},
                output_node_id=required["UNTRACED_COMFYUI_QC_OUTPUT_NODE"],
            )
        except LocalCharacterRigQCError as exc:
            raise CharacterAssetStageError("Local ComfyUI vision QC configuration failed: " + str(exc)) from exc
    return CloudflareCharacterRigQC(
        worker_url=worker_url, token=token, project_id=project_id,
        user_id=user_id, session=session,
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
    """Generate or resume the dynamic Character Bible rig packs for one QC-approved project."""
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
    qc_agent = qc_supervisor or _build_qc_supervisor(
        worker_url=worker, token=runner_token, project_id=project_id,
        user_id=user_id, session=session,
    )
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
        asset_loader=load_asset, on_asset=save_asset, qc_supervisor=qc_agent,
    )
    if any(not item.get("qc", {}).get("complete") for item in result["character_packs"]):
        raise CharacterAssetStageError("At least one generated character rig pack did not pass strict asset QC.")
    return {
        **result,
        "project_id": project_id,
        "status": "ready_for_animation_authoring",
        "storage": "private_google_drive",
        "existing_scene_images_modified": False,
        "images_sent_to_telegram": False,
        "paid_services_allowed": False,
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
    }
