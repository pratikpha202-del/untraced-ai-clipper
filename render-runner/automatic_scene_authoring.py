"""Automatic, free-only Telegram story-to-owned-2D render preparation.

The compiler reuses approved Character Bible entries, structurally validated private Drive
rig packs and saved scene prompts. It authors independent procedural background
plates locally, derives face-state drawings from the already-approved eye/mouth
layers, and compiles real rig motion. It never uses flattened scene images as
backgrounds and never enables slideshow fallback.
"""
from __future__ import annotations

import copy
import io
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

from animation_assets import (
    attach_private_character_manifests,
    build_private_character_asset_map,
    download_private_drive_character_asset,
    safe_asset_destination,
)
from services.procedural_scene_director import compile_owned_scene_project
from services.telegram_animation_compiler import compile_telegram_project_animation_plan
from untraced_2d_engine.procedural_backgrounds import build_procedural_background_plate
from untraced_2d_engine.procedural_art import build_image_less_project
from untraced_2d_engine.scene_asset_workflow import plan_scene_assets


class AutomaticSceneAuthoringError(ValueError):
    """Saved Telegram checkpoints cannot safely become a complete 2D project."""


def _use_saved_background_checkpoint(world_theme: str, image_role: str) -> bool:
    """Historical era locks prefer a fresh local period-safe plate over an old saved plate."""
    return str(world_theme or "").strip() != "historical_ancient" and str(image_role or "") == "background_only"


def _character_ids(project: dict[str, Any]) -> list[str]:
    bible = (project.get("production") or {}).get("character_bible") or {}
    values = bible.get("characters") if isinstance(bible, dict) else None
    if not isinstance(values, list):
        raise AutomaticSceneAuthoringError("Approved Character Bible is missing or malformed.")
    result: list[str] = []
    for item in values:
        if not isinstance(item, dict):
            raise AutomaticSceneAuthoringError("Character Bible entries must be objects.")
        identifier = str(item.get("character_id") or item.get("id") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identifier):
            raise AutomaticSceneAuthoringError("Character Bible contains an invalid stable character ID.")
        if identifier in result:
            raise AutomaticSceneAuthoringError("Character Bible contains duplicate character IDs.")
        result.append(identifier)
    return result



def _has_complete_saved_private_rigs(project: dict[str, Any]) -> bool:
    """Return true only when every Character Bible identity has a complete private Drive rig pack."""
    production = project.get("production") or {}
    try:
        identifiers = set(_character_ids(project))
        if not identifiers:
            return False
        build_private_character_asset_map(
            production.get("character_assets") or {}, character_ids=identifiers
        )
        return True
    except (AutomaticSceneAuthoringError, TypeError, ValueError):
        return False


def _make_vertical_variant(source: Path, destination: Path, factor: float) -> None:
    with Image.open(source) as opened:
        image = opened.convert("RGBA")
    bbox = image.getchannel("A").getbbox()
    if bbox is None:
        raise AutomaticSceneAuthoringError("Eye/mouth layer is fully transparent.")
    crop = image.crop(bbox)
    width = max(2, round(crop.width * (1.0 if factor < 1 else min(1.12, factor))))
    height = max(2, round(crop.height * factor))
    resized = crop.resize((width, height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", image.size, (0, 0, 0, 0))
    left = max(0, min(image.width - width, round((bbox[0] + bbox[2] - width) / 2)))
    top = max(0, min(image.height - height, round((bbox[1] + bbox[3] - height) / 2)))
    canvas.alpha_composite(resized, (left, top))
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination, format="PNG", optimize=True)


def _prepare_expression_states(characters: dict[str, Any], root: Path) -> None:
    """Add derived blink and three-mouth-state drawings without changing source art."""
    for character_id, definition in characters.items():
        rig = definition.get("rig") if isinstance(definition, dict) else None
        if not isinstance(rig, list):
            raise AutomaticSceneAuthoringError("Character " + character_id + " has no assembled rig.")
        for part in rig:
            if not isinstance(part, dict):
                continue
            part_id = str(part.get("id") or "")
            if part_id not in {"eyes", "mouth"}:
                continue
            source_rel = str(part.get("asset") or "")
            source = safe_asset_destination(root, source_rel)
            if not source.is_file():
                raise AutomaticSceneAuthoringError("Missing local " + part_id + " art for " + character_id)
            base = Path(source_rel)
            if part_id == "eyes":
                closed_rel = str(base.with_name("eyes_closed.png")).replace("\\", "/")
                _make_vertical_variant(source, safe_asset_destination(root, closed_rel), 0.12)
                part["states"] = {"open": source_rel, "closed": closed_rel}
            else:
                half_rel = str(base.with_name("mouth_half.png")).replace("\\", "/")
                open_rel = str(base.with_name("mouth_open.png")).replace("\\", "/")
                _make_vertical_variant(source, safe_asset_destination(root, half_rel), 1.55)
                _make_vertical_variant(source, safe_asset_destination(root, open_rel), 2.15)
                part["states"] = {"closed": source_rel, "half": half_rel, "open": open_rel}
            part["transition_seconds"] = 0.08


def _download_background_only_scene(
    scene: dict[str, Any],
    project: dict[str, Any],
    *,
    worker_url: str,
    token: str,
    session: Any,
    destination: Path,
) -> None:
    """Restore a separately generated background plate from the owner's private Drive."""
    if not worker_url or not token or session is None:
        raise AutomaticSceneAuthoringError("Background-only scene requires authenticated private Drive download access.")
    try:
        scene_number = int(scene.get("scene") or 0)
    except (TypeError, ValueError) as exc:
        raise AutomaticSceneAuthoringError("Background-only scene number is invalid.") from exc
    response = session.get(
        worker_url.rstrip("/") + "/render-scene-image",
        headers={"Authorization": "Bearer " + token, "Accept": "application/octet-stream"},
        params={
            "project_id": str(project.get("project_id") or ""),
            "user_id": str(project.get("owner_user_id") or ""),
            "scene": scene_number,
        },
        timeout=(30, 180),
    )
    if not getattr(response, "ok", False) or not getattr(response, "content", b""):
        raise AutomaticSceneAuthoringError(
            "Private Drive background download failed for scene "
            + str(scene_number) + " (HTTP " + str(getattr(response, "status_code", "unknown")) + ")."
        )
    try:
        with Image.open(io.BytesIO(response.content)) as source:
            source.verify()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(io.BytesIO(response.content)) as source:
            source.convert("RGBA").save(destination, format="PNG", optimize=True)
    except Exception as exc:
        raise AutomaticSceneAuthoringError(
            "Private Drive background is not a valid image for scene " + str(scene_number) + "."
        ) from exc


def _apply_visual_revision_plan(project: dict[str, Any]) -> tuple[int, str]:
    render = project.get("render") or {}
    feedback = render.get("revision_feedback") or {}
    plan = feedback.get("plan") if isinstance(feedback, dict) else None
    if not isinstance(plan, dict):
        return 0, ""
    audio_changes = [
        item for item in (plan.get("audio_changes") or [])
        if isinstance(item, dict) and (
            str(item.get("narration_or_dialogue") or "").strip()
            or str(item.get("sync_change") or "").strip()
            or str(item.get("music_sfx_change") or "").strip()
        )
    ]
    if audio_changes:
        raise AutomaticSceneAuthoringError(
            "The saved feedback plan requests narration/audio changes, but this automatic render path only applies visual scene corrections. Voice regeneration is required; the old audio will not be silently reused."
        )
    changes = {
        str(item.get("scene_id") or "").strip(): item
        for item in (plan.get("scene_changes") or [])
        if isinstance(item, dict) and str(item.get("scene_id") or "").strip()
    }
    scenes = (project.get("production") or {}).get("scenes") or []
    applied = 0
    for index, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            continue
        number = scene.get("scene", index)
        scene_id = "scene_" + str(int(number)).zfill(3) if str(number).isdigit() else "scene_" + str(index).zfill(3)
        change = changes.get(scene_id) or changes.get(str(number))
        if not change:
            continue
        visual = str(change.get("visual_change") or "").strip()
        action = str(change.get("action_change") or "").strip()
        camera = str(change.get("camera_change") or "").strip()
        timing = str(change.get("timing_change") or "").strip()
        if visual:
            base = str(scene.get("visual_description") or scene.get("image_prompt") or "").strip()
            scene["visual_description"] = (base + " Revision direction: " + visual).strip()[:1800]
        if action:
            base = str(scene.get("action") or "").strip()
            scene["action"] = (base + " Revision direction: " + action).strip()[:1200]
        if camera:
            base = str(scene.get("camera") or "").strip()
            scene["camera"] = (base + " Revision direction: " + camera).strip()[:600]
        if timing:
            base = str(scene.get("continuity_notes") or "").strip()
            scene["continuity_notes"] = (base + " Timing direction: " + timing).strip()[:600]
        applied += 1
    return applied, str(plan.get("summary") or "")


def prepare_automatic_owned_animation(
    project: dict[str, Any],
    *,
    worker_url: str,
    token: str,
    session: Any,
) -> dict[str, Any]:
    """Return a renderer project, private-Drive descriptors and generated BG bytes."""
    if not isinstance(project, dict):
        raise AutomaticSceneAuthoringError("Telegram project payload must be an object.")
    project = copy.deepcopy(project)
    revised_scene_count, revision_summary = _apply_visual_revision_plan(project)
    production = project.get("production") or {}
    scenes = production.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise AutomaticSceneAuthoringError("Saved scene prompt checkpoints are missing.")
    if not isinstance(production.get("character_bible"), dict):
        raise AutomaticSceneAuthoringError("Approved Character Bible is missing.")

    declared_character_ids = _character_ids(project)
    if not declared_character_ids:
        background_only_scenes = all(
            isinstance(scene, dict)
            and scene.get("image_role") == "background_only"
            and bool(scene.get("drive_file_id"))
            and (scene.get("qc") or {}).get("status") in {"passed", "deferred"}
            for scene in scenes
        )
        if production.get("image_generation_mode") != "background_only" or not background_only_scenes:
            raise AutomaticSceneAuthoringError(
                "Characterless rendering is allowed only when every scene has a saved, structurally validated background-only Drive image."
            )
        try:
            plan_result = compile_telegram_project_animation_plan(
                project, character_reference_paths={}, aspect_ratio="9:16"
            )
            plan = plan_result["animation_project"]
            plan["duration_policy"] = "owned_renderer"
            source_timing = {
                str(item.get("scene_id")): item
                for item in (plan_result.get("source_timing") or [])
                if isinstance(item, dict)
            }
            for scene in plan.get("scenes", []):
                timing = source_timing.get(str(scene.get("id") or ""), {})
                raw_duration = timing.get("source_duration_seconds")
                if raw_duration is None and timing.get("source_start_seconds") is not None and timing.get("source_end_seconds") is not None:
                    raw_duration = float(timing["source_end_seconds"]) - float(timing["source_start_seconds"])
                if raw_duration is not None:
                    exact_duration = float(raw_duration)
                    if not math.isfinite(exact_duration) or not 0.1 <= exact_duration <= 180:
                        raise AutomaticSceneAuthoringError("Saved scene timing is outside the owned renderer's safe range for " + str(scene.get("id")))
                    scene["duration_seconds"] = round(exact_duration, 3)
                if scene.get("character_ids") or scene.get("dialogues"):
                    raise AutomaticSceneAuthoringError("Background-only project unexpectedly references a character or dialogue speaker.")
            with tempfile.TemporaryDirectory(prefix="untraced-background-only-") as directory:
                root = Path(directory)
                background_paths: dict[str, str] = {}
                background_bytes: dict[str, bytes] = {}
                for index, source_scene in enumerate(scenes, start=1):
                    scene_id = "scene_" + str(int(source_scene.get("scene") or index)).zfill(3)
                    relative = "backgrounds/" + scene_id + ".png"
                    destination = safe_asset_destination(root, relative)
                    _download_background_only_scene(
                        source_scene, project, worker_url=worker_url, token=token,
                        session=session, destination=destination,
                    )
                    background_paths[scene_id] = relative
                    background_bytes[relative] = destination.read_bytes()
                compiled = compile_owned_scene_project(
                    plan, scene_backgrounds=background_paths, character_rigs={}, fps=24
                )
                # A background-only composition is still a complete owned 2D
                # animation: its motion comes from scene-specific camera moves,
                # not character rigs. Mark it explicitly so resolve_render_mode
                # accepts the no-rig manifest without falling back to a slideshow.
                compiled["image_less_mode"] = True
                compiled["background_only_mode"] = True
                # Defense in depth: this branch owns only environment plates and
                # camera motion. Do not pass any authored rig sprites downstream.
                for compiled_scene in compiled.get("scenes") or []:
                    compiled_scene["sprites"] = []
                    compiled_scene["character_ids"] = []
                compiled["characters"] = {}
                compiled["automatic_scene_authoring"] = {
                    "schema_version": 1,
                    "compiler": "telegram_background_only_environment_animation",
                    "character_mode": "none",
                    "camera_motion": "scene_specific_pan_zoom_parallax",
                    "background_provider": "private_drive_background_only",
                    "background_scene_count": len(background_paths),
                    "background_qc": "structural_file_validation_only",
                    "final_visual_review_required": True,
                    "character_count": 0,
                    "character_ids": [],
                    "slideshow_fallback": False,
                    "paid_services_allowed": False,
                    "revision_applied": revised_scene_count > 0,
                    "revision_scene_count": revised_scene_count,
                    "revision_summary": revision_summary,
                }
                compiled["script_metadata"] = {
                    **(compiled.get("script_metadata") or {}),
                    "source_timing": plan_result.get("source_timing") or [],
                }
                return {
                    "animation_project": compiled,
                    "animation_drive_assets": {},
                    "generated_backgrounds": background_bytes,
                    "scene_count": len(compiled.get("scenes") or []),
                    "character_count": 0,
                    "background_count": len(background_paths),
                }
        except AutomaticSceneAuthoringError:
            raise
        except Exception as exc:
            raise AutomaticSceneAuthoringError("Background-only environment authoring failed: " + str(exc)) from exc

    quota_free_mode = str(production.get("render_engine_mode") or "").strip().lower() == "quota_free_procedural"
    saved_private_rigs_available = quota_free_mode and _has_complete_saved_private_rigs(project)

    # Explicit quota-free mode prefers the owner's already-checkpointed private
    # rig packs when every scene character has a complete, hash-verified descriptor
    # set. Only fall back to locally generated rigs when no complete saved set exists.
    # Scene backgrounds remain independently authored locally; no image provider or
    # scene-image checkpoint is required in this mode.
    if quota_free_mode and not saved_private_rigs_available:
        all_ids = _character_ids(project)
        references = {identifier: ["procedural-only/" + identifier + "/reference-not-used.png"] for identifier in all_ids}
        try:
            plan_result = compile_telegram_project_animation_plan(
                project, character_reference_paths=references, aspect_ratio="9:16"
            )
            plan = plan_result["animation_project"]
            source_timing = {
                str(item.get("scene_id")): item
                for item in (plan_result.get("source_timing") or [])
                if isinstance(item, dict)
            }
            for scene in plan.get("scenes", []):
                timing = source_timing.get(str(scene.get("id") or ""), {})
                raw_duration = timing.get("source_duration_seconds")
                if raw_duration is None and timing.get("source_start_seconds") is not None and timing.get("source_end_seconds") is not None:
                    raw_duration = float(timing["source_end_seconds"]) - float(timing["source_start_seconds"])
                if raw_duration is not None:
                    exact_duration = float(raw_duration)
                    if not math.isfinite(exact_duration) or not 0.1 <= exact_duration <= 180:
                        raise AutomaticSceneAuthoringError("Saved scene timing is outside the owned renderer's safe range for " + str(scene.get("id")))
                    scene["duration_seconds"] = round(exact_duration, 3)
            used_ids = {
                str(identifier)
                for scene in plan.get("scenes", [])
                for identifier in scene.get("character_ids", [])
            }
            if not used_ids:
                raise AutomaticSceneAuthoringError(
                    "No Character Bible identities could be matched to saved scene prompts; refusing to invent character placement."
                )
            plan["characters"] = {
                key: value for key, value in plan.get("characters", {}).items() if key in used_ids
            }
            plan["image_less_mode"] = True
            plan["duration_policy"] = "owned_renderer"
            # Validate that local procedural assets can be built, but do not return
            # the generated rig paths from this temporary directory. The render
            # worker must build the assets again inside its own persistent render
            # workspace; otherwise those paths point to deleted temporary files.
            with tempfile.TemporaryDirectory(prefix="untraced-procedural-author-") as directory:
                validation = build_image_less_project(copy.deepcopy(plan), Path(directory))
                if not validation.get("image_less_generated"):
                    raise AutomaticSceneAuthoringError("Local procedural art generation did not complete.")
            animation = dict(plan)
            animation["image_less_mode"] = True
            animation["automatic_scene_authoring"] = {
                "schema_version": 1,
                "compiler": "telegram_story_to_quota_free_procedural_2d",
                "character_mode": "locally_generated_stylized_rigs",
                "external_image_provider": "none",
                "external_ai_required": False,
                "visual_qc": "structural_only",
                "final_visual_review_required": True,
                "character_count": len(used_ids),
                "character_ids": sorted(used_ids),
                "slideshow_fallback": False,
                "paid_services_allowed": False,
                "existing_scene_image_checkpoints_modified": False,
                "revision_applied": revised_scene_count > 0,
                "revision_scene_count": revised_scene_count,
                "revision_summary": revision_summary,
            }
            animation["script_metadata"] = {
                **(animation.get("script_metadata") or {}),
                "source_timing": plan_result.get("source_timing") or [],
            }
            return {
                "animation_project": animation,
                "animation_drive_assets": {},
                "generated_backgrounds": {},
                "scene_count": len(animation.get("scenes") or []),
                "character_count": len(used_ids),
                "background_count": len(animation.get("scenes") or []),
            }
        except AutomaticSceneAuthoringError:
            raise
        except Exception as exc:
            raise AutomaticSceneAuthoringError("Quota-free procedural authoring failed: " + str(exc)) from exc

    if saved_private_rigs_available:
        # Reuse complete saved private rigs without requiring provider-generated
        # scene images. Mark scene plates procedural in this render-only copy so
        # the original project checkpoints and image-role metadata stay untouched.
        production["character_asset_generation"] = {"status": "ready"}
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            saved_background_is_valid = (
                scene.get("image_role") == "background_only"
                and bool(scene.get("drive_file_id"))
                and (scene.get("qc") or {}).get("status") in {"passed", "deferred"}
            )
            if not saved_background_is_valid:
                scene["image_role"] = "procedural"
    elif production.get("character_asset_generation", {}).get("status") != "ready":
        raise AutomaticSceneAuthoringError("All canonical character rig packs must be structurally ready first.")
    if not saved_private_rigs_available and any(
        not isinstance(scene, dict)
        or not scene.get("drive_file_id")
        or (scene.get("qc") or {}).get("status") not in {"passed", "deferred"}
        for scene in scenes
    ):
        raise AutomaticSceneAuthoringError("Every scene must have a structurally validated private Drive image checkpoint.")

    all_ids = _character_ids(project)
    references = {identifier: ["characters/" + identifier + "/character_reference.png"] for identifier in all_ids}
    try:
        plan_result = compile_telegram_project_animation_plan(
            project, character_reference_paths=references, aspect_ratio="9:16"
        )
    except Exception as exc:
        raise AutomaticSceneAuthoringError("Saved story could not be compiled: " + str(exc)) from exc
    plan = plan_result["animation_project"]
    # The provider prompt adapter rounds to supported 4/6/8-second clips. The
    # owned renderer is not bound by that provider limit, so restore exact saved
    # narration timing whenever the Telegram checkpoint contains it.
    source_timing = {
        str(item.get("scene_id")): item
        for item in (plan_result.get("source_timing") or [])
        if isinstance(item, dict)
    }
    for scene in plan.get("scenes", []):
        timing = source_timing.get(str(scene.get("id") or ""), {})
        raw_duration = timing.get("source_duration_seconds")
        if raw_duration is None and timing.get("source_start_seconds") is not None and timing.get("source_end_seconds") is not None:
            try:
                raw_duration = float(timing["source_end_seconds"]) - float(timing["source_start_seconds"])
            except (TypeError, ValueError):
                raw_duration = None
        if raw_duration is not None:
            try:
                exact_duration = float(raw_duration)
            except (TypeError, ValueError) as exc:
                raise AutomaticSceneAuthoringError("Saved scene timing is not numeric for " + str(scene.get("id"))) from exc
            if not math.isfinite(exact_duration) or not 0.1 <= exact_duration <= 180:
                raise AutomaticSceneAuthoringError("Saved scene timing is outside the owned renderer's safe range for " + str(scene.get("id")))
            scene["duration_seconds"] = round(exact_duration, 3)
    plan["duration_policy"] = "owned_renderer"
    used_ids = {
        str(identifier)
        for scene in plan.get("scenes", [])
        for identifier in scene.get("character_ids", [])
    }
    if not used_ids:
        raise AutomaticSceneAuthoringError(
            "No Character Bible identities could be matched to the saved scene prompts; refusing to invent character placement."
        )

    try:
        descriptors = build_private_character_asset_map(
            production.get("character_assets") or {}, character_ids=used_ids
        )
    except Exception as exc:
        raise AutomaticSceneAuthoringError("A scene-referenced private rig is incomplete: " + str(exc)) from exc

    with tempfile.TemporaryDirectory(prefix="untraced-auto-author-") as directory:
        root = Path(directory)
        for relative, spec in descriptors.items():
            destination = safe_asset_destination(root, relative)
            try:
                download_private_drive_character_asset(
                    worker_url=worker_url,
                    token=token,
                    project_id=str(project.get("project_id") or ""),
                    user_id=str(project.get("owner_user_id") or ""),
                    character_id=str(spec.get("character_id") or ""),
                    asset_type=str(spec.get("asset_type") or ""),
                    asset_name=str(spec.get("asset_name") or ""),
                    expected_sha256=str(spec.get("sha256") or ""),
                    destination=destination,
                    session=session,
                )
            except Exception as exc:
                raise AutomaticSceneAuthoringError(
                    "Could not restore structurally validated private rig asset " + relative + ": " + str(exc)
                ) from exc

        # Keep only characters actually used by the approved scene prompts.
        plan["characters"] = {
            key: value for key, value in plan.get("characters", {}).items() if key in used_ids
        }
        try:
            attached = attach_private_character_manifests(plan, descriptors, root)
        except Exception as exc:
            raise AutomaticSceneAuthoringError("Private rig manifest validation failed: " + str(exc)) from exc
        _prepare_expression_states(attached.get("characters") or {}, root)

        background_paths: dict[str, str] = {}
        background_bytes: dict[str, bytes] = {}
        # A stable location_id reuses one environment plate across all shots in
        # that location. Different camera moves then create shot variety without
        # changing the architecture, time-of-day palette or weather at random.
        background_by_location: dict[str, tuple[str, bool]] = {}
        source_scenes = {
            "scene_" + str(int(item.get("scene") or index)).zfill(3): item
            for index, item in enumerate(scenes, start=1)
            if isinstance(item, dict)
        }
        background_drive_count = 0
        licensed_background_count = 0
        # Optional shared-vault integration: only exact-license, SHA-256 verified
        # bundles are eligible. Private Drive assets are deliberately excluded here
        # because their rights cannot be machine-verified.
        shared_asset_root = os.environ.get("UNTRACED_SHARED_ASSET_ROOT", "").strip()
        licensed_backgrounds: dict[str, str] = {}
        licensed_asset_plan: dict[str, Any] = {
            "status": "disabled",
            "reason": "UNTRACED_SHARED_ASSET_ROOT is not configured",
            "licensed_background_matches": 0,
            "still_image_requests": 0,
            "engine_motion_jobs": 0,
        }
        if shared_asset_root:
            planner_scenes = []
            for planner_scene in plan.get("scenes", []):
                visual_text = " ".join(str(planner_scene.get(key) or "") for key in (
                    "world_theme", "background_description", "visual_description",
                    "environment_lock", "location_name",
                ))
                tags = list(dict.fromkeys(re.findall(r"[a-z0-9]{3,}", visual_text.lower())))[:16]
                planner_scenes.append({
                    "description": visual_text or str(planner_scene.get("id") or "scene background"),
                    "assets_needed": [{"role": "background", "tags": tags or ["background"]}],
                })
            try:
                asset_plan = plan_scene_assets(
                    {"story_type": str(project.get("title") or project.get("story_title") or "story"),
                     "visual_style": str((production.get("character_bible") or {}).get("visual_style") or "cinematic 2D"),
                     "aspect_ratio": "9:16", "scenes": planner_scenes},
                    root / "asset_planner",
                    shared_assets_root=shared_asset_root,
                    allow_download_fallback=False,
                )
                for scene_result in asset_plan.get("resolved_scenes", []):
                    scene_number = int(scene_result.get("scene_number") or 0)
                    scene_key = str((plan.get("scenes") or [])[scene_number - 1].get("id") or "") if 0 < scene_number <= len(plan.get("scenes") or []) else ""
                    for item in scene_result.get("assets", []):
                        asset = item.get("asset") or {}
                        if scene_key and item.get("source") == "licensed_bundle" and item.get("role") == "background":
                            licensed_backgrounds[scene_key] = str(asset.get("path") or "")
                licensed_asset_plan = {
                    "status": "completed",
                    "licensed_background_matches": len(licensed_backgrounds),
                    "still_image_requests": len(asset_plan.get("flow_requests") or []),
                    "engine_motion_jobs": len(asset_plan.get("engine_motion_jobs") or []),
                    "render_ready": bool(asset_plan.get("render_ready")),
                    "attribution": asset_plan.get("attribution") or [],
                }
            except Exception as exc:
                raise AutomaticSceneAuthoringError(
                    "Shared licensed asset planning failed safely: " + str(exc)
                ) from exc
        # Expression drawings are derived from the approved eye/mouth source PNGs.
        # Ship them alongside background plates so the render worker can recreate
        # the same stateful rig after its own private-Drive download/manifest attach.
        for character_id, definition in (attached.get("characters") or {}).items():
            for part in definition.get("rig") or []:
                states = part.get("states") or {}
                for state_path in states.values():
                    if state_path and state_path != part.get("asset"):
                        state_file = safe_asset_destination(root, str(state_path))
                        background_bytes[str(state_path)] = state_file.read_bytes()
        for scene in plan.get("scenes", []):
            scene_id = str(scene.get("id") or "")
            world_theme = str(scene.get("world_theme") or plan.get("world_theme") or "modern_urban")
            location_id = str(scene.get("location_id") or "").strip()
            location_key = location_id or scene_id
            cached_background = background_by_location.get(location_key)
            if cached_background:
                relative, from_drive = cached_background
                if from_drive:
                    background_drive_count += 1
                background_paths[scene_id] = relative
                continue

            if location_id:
                # Use only the Character Bible's locked location description for
                # the shared plate. Scene-specific actions belong in the foreground,
                # not in a fresh architectural redesign on every cut.
                description_parts = (
                    project.get("title"), project.get("story_title"), project.get("era"),
                    world_theme, scene.get("location_name"), scene.get("environment_lock"),
                )
            else:
                description_parts = (
                    project.get("title"), project.get("story_title"), project.get("era"),
                    world_theme, scene.get("background_description"),
                    scene.get("visual_description"), scene.get("action"),
                    scene.get("emotion"), scene.get("camera"),
                )
            description = " ".join(str(value or "") for value in description_parts).strip()
            safe_location = re.sub(r"[^A-Za-z0-9_-]+", "_", location_id)[:64] if location_id else scene_id
            relative = "backgrounds/location_" + safe_location + ".png" if location_id else "backgrounds/" + scene_id + ".png"
            destination = safe_asset_destination(root, relative)
            source_scene = source_scenes.get(scene_id) or {}
            from_drive = False
            try:
                # Reuse a shared background only when its bundle license and SHA-256
                # were verified by the planner. Historical era locks still take priority.
                licensed_path = licensed_backgrounds.get(scene_id)
                if world_theme == "historical_ancient":
                    build_procedural_background_plate(description, destination, scene_id)
                elif licensed_path:
                    from PIL import Image
                    with Image.open(licensed_path) as licensed_image:
                        licensed_image.verify()
                    import shutil
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(licensed_path, destination)
                    licensed_background_count += 1
                elif _use_saved_background_checkpoint(world_theme, str(source_scene.get("image_role") or "")):
                    _download_background_only_scene(
                        source_scene, project, worker_url=worker_url, token=token,
                        session=session, destination=destination,
                    )
                    from_drive = True
                    background_drive_count += 1
                else:
                    build_procedural_background_plate(description, destination, scene_id)
            except Exception as exc:
                raise AutomaticSceneAuthoringError("Background authoring failed for " + scene_id + ": " + str(exc)) from exc
            background_by_location[location_key] = (relative, from_drive)
            background_paths[scene_id] = relative
            background_bytes[relative] = destination.read_bytes()

        try:
            compiled = compile_owned_scene_project(
                plan,
                scene_backgrounds=background_paths,
                character_rigs=attached.get("characters") or {},
                fps=24,
            )
        except Exception as exc:
            raise AutomaticSceneAuthoringError("Owned animation scene compilation failed: " + str(exc)) from exc

        compiled["automatic_scene_authoring"] = {
            "schema_version": 1,
            "compiler": "telegram_story_to_owned_2d",
            "character_mode": "reused_private_drive_rigs" if saved_private_rigs_available else "reused_project_private_rigs",
            "quota_free_scene_backgrounds": bool(quota_free_mode),
            "background_provider": (
                "private_drive_background_only" if background_drive_count == len(background_paths)
                else ("mixed_licensed_and_procedural" if licensed_background_count and not background_drive_count
                      else ("mixed_private_drive_and_procedural" if background_drive_count
                            else ("shared_licensed_and_procedural" if licensed_background_count else "local_procedural_art")))
            ),
            "licensed_background_scene_count": licensed_background_count,
            "background_drive_scene_count": background_drive_count,
            "background_scene_count": len(background_paths),
            "licensed_asset_plan": licensed_asset_plan,
            "background_qc": "structural_file_validation_only",
            "final_visual_review_required": True,
            "character_count": len(used_ids),
            "character_ids": sorted(used_ids),
            "slideshow_fallback": False,
            "paid_services_allowed": False,
            "revision_applied": revised_scene_count > 0,
            "revision_scene_count": revised_scene_count,
            "revision_summary": revision_summary,
        }
        compiled["script_metadata"] = {
            **(compiled.get("script_metadata") or {}),
            "source_timing": plan_result.get("source_timing") or [],
        }
        filtered_descriptors = {
            path: spec for path, spec in descriptors.items()
            if str(spec.get("character_id") or "") in used_ids
        }
        return {
            "animation_project": compiled,
            "animation_drive_assets": filtered_descriptors,
            "generated_backgrounds": background_bytes,
            "scene_count": len(compiled.get("scenes") or []),
            "character_count": len(used_ids),
            "background_count": len(background_paths),
        }
