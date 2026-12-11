"""Scene-by-scene asset-first planning with remote and opt-in licensed-download fallback.

Only explicitly QC-approved animation clips are reused. Missing requirements become
Flow request records only after configured remote/download fallback; this module never silently substitutes a still image or a paid image provider.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from .asset_fallback_router import route_asset_delivery

APPROVED_LICENSES = {"CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "OGA-BY-3.0", "OGA-BY-4.0"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


class SceneAssetWorkflowError(ValueError):
    """Invalid scene requirements or unsafe asset metadata."""


def _digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _safe_asset(bundle_root: Path, relative: str) -> Path:
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise SceneAssetWorkflowError(f"unsafe asset path: {relative}")
    path = (bundle_root / rel).resolve()
    if bundle_root.resolve() not in path.parents or not path.is_file():
        raise SceneAssetWorkflowError(f"missing or escaped asset: {relative}")
    return path


def _load_catalog(
    assets_root: Path, shared_assets_root: str | Path | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load project bundles plus an optional cross-project shared vault.

    Both locations use the same exact-license, safe-path and SHA-256 checks.
    Shared assets are read-only here; imports remain explicit and happen elsewhere.
    """
    images: list[dict[str, Any]] = []
    clips: list[dict[str, Any]] = []
    roots: list[tuple[Path, str]] = [(assets_root.resolve(), "project")]
    if shared_assets_root:
        shared = Path(shared_assets_root).expanduser().resolve()
        if shared != roots[0][0]:
            roots.append((shared, "shared"))
    for library_root, scope in roots:
        for manifest_path in sorted(library_root.glob("bundles/**/untraced_bundle_manifest.json")):
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            license_id = str(manifest.get("license_id", ""))
            if manifest.get("license_status") != "approved" or license_id not in APPROVED_LICENSES:
                continue
            bundle_root = manifest_path.parent.resolve()
            for entry in manifest.get("files", []):
                relative = str(entry.get("path", ""))
                path = _safe_asset(bundle_root, relative)
                if _digest(path) != entry.get("sha256"):
                    raise SceneAssetWorkflowError(f"asset hash mismatch: {relative}")
                if path.suffix.lower() not in IMAGE_SUFFIXES:
                    continue
                images.append({
                    "path": str(path),
                    "relative_path": f"{scope}/" + path.relative_to(library_root).as_posix(),
                    "library_scope": scope,
                    "pack_id": str(manifest.get("pack_id", bundle_root.name)),
                    "filename": path.name, "role": entry.get("role_candidate", "image_candidate"),
                    "tags": sorted(set(re.findall(
                        r"[a-z0-9]+",
                        " ".join([relative, *map(str, manifest.get("tags", [])), *map(str, entry.get("tags", []))]).lower()
                    ))),
                    "license_id": license_id, "attribution_text": manifest.get("attribution_text", ""),
                    "attribution_required": bool(manifest.get("attribution_required")),
                })
            # Clips are authored/QC metadata, never inferred from filenames or sprite-sheet geometry.
            for clip_id, clip in (manifest.get("animation_clips") or {}).items():
                if not isinstance(clip, dict) or clip.get("qc_status") != "approved":
                    continue
                frames = clip.get("frames")
                fps = clip.get("fps")
                if not isinstance(frames, list) or not frames or not isinstance(fps, (int, float)) or fps <= 0:
                    continue
                safe_frames = [_safe_asset(bundle_root, str(frame)) for frame in frames]
                clips.append({
                    "clip_id": str(clip_id), "path": [str(frame) for frame in safe_frames],
                    "library_scope": scope,
                    "tags": sorted(set(re.findall(
                        r"[a-z0-9]+",
                        " ".join([str(clip_id), *map(str, clip.get("tags", [])), *map(str, manifest.get("tags", []))]).lower()
                    ))),
                    "fps": fps, "loop": bool(clip.get("loop", False)),
                    "license_id": license_id, "attribution_text": manifest.get("attribution_text", ""),
                    "attribution_required": bool(manifest.get("attribution_required")),
                })
    return images, clips


def _load_drive_library(
    project_root: str | Path,
) -> list[dict[str, Any]]:
    """Load explicitly imported Drive images as user-supplied references.

    Drive assets have no machine-verifiable license record in this manifest.
    They are never considered unless the caller separately confirms usage rights.
    """
    from PIL import Image, UnidentifiedImageError

    root = Path(project_root).expanduser().resolve()
    manifest_path = root / "assets" / "drive_library" / "drive_assets_manifest.json"
    if not manifest_path.is_file():
        return []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SceneAssetWorkflowError("Drive asset manifest is unreadable") from exc
    if manifest.get("source") != "google_drive" or manifest.get("schema_version") != 1:
        raise SceneAssetWorkflowError("unsupported Drive asset manifest")
    entries = manifest.get("assets")
    if not isinstance(entries, list):
        raise SceneAssetWorkflowError("Drive asset manifest assets must be a list")
    role_map = {
        "background_reference": "background_candidate",
        "character_reference": "character_or_animation_candidate",
        "effect_reference": "image_candidate",
        "visual_reference": "image_candidate",
    }
    images = []
    seen_ids = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise SceneAssetWorkflowError("Drive asset entries must be objects")
        file_id = str(entry.get("drive_file_id") or "")
        if not file_id or file_id in seen_ids:
            raise SceneAssetWorkflowError("Drive asset IDs must be unique and non-empty")
        seen_ids.add(file_id)
        role_candidate = role_map.get(str(entry.get("role") or ""))
        if not role_candidate:
            continue
        relative = str(entry.get("local_path") or "")
        rel = Path(relative)
        if not relative or rel.is_absolute() or ".." in rel.parts:
            raise SceneAssetWorkflowError(f"unsafe Drive asset path: {relative}")
        path = (root / rel).resolve()
        if root not in path.parents or not path.is_file():
            raise SceneAssetWorkflowError(f"missing or escaped Drive asset: {relative}")
        try:
            with Image.open(path) as image:
                image.verify()
        except (UnidentifiedImageError, OSError) as exc:
            raise SceneAssetWorkflowError(f"invalid Drive reference image: {relative}") from exc
        name = str(entry.get("name") or path.name)
        tags = sorted(set(re.findall(r"[a-z0-9]+", f"{name} {entry.get('role', '')}".lower())))
        images.append({
            "path": str(path),
            "relative_path": rel.as_posix(),
            "library_scope": "user_drive",
            "pack_id": "user-drive-library",
            "filename": path.name,
            "role": role_candidate,
            "tags": tags,
            "license_id": "USER_SUPPLIED_UNVERIFIED",
            "license_status": "unverified_user_supplied",
            "attribution_required": False,
            "attribution_text": "",
            "drive_file_id": file_id,
            "source_folder_id": str(entry.get("source_folder_id") or ""),
        })
    return images

def _best(items: list[dict[str, Any]], tags: list[str]) -> dict[str, Any] | None:
    wanted = {str(tag).lower() for tag in tags}
    scored = [(len(wanted.intersection(item.get("tags", []))), item) for item in items]
    scored = [(score, item) for score, item in scored if score > 0]
    if not scored:
        return None
    score = max(value for value, _ in scored)
    winners = [item for value, item in scored if value == score]
    if len(winners) != 1:
        raise SceneAssetWorkflowError(
            "ambiguous asset match; add a more specific tag or explicit asset path: "
            + ", ".join(str(item.get("relative_path") or item.get("clip_id")) for item in winners[:8])
        )
    return dict(winners[0])


def plan_scene_assets(
    script: dict[str, Any], assets_root: str | Path, *, allow_download_fallback: bool | None = None, shared_assets_root: str | Path | None = None, drive_assets_root: str | Path | None = None, include_user_drive_assets: bool = False, user_confirms_drive_asset_rights: bool = False
) -> dict[str, Any]:
    """Resolve local packs, try permitted remote references and opt-in downloads, then queue eligible still-image gaps.

    Each scene must declare assets_needed as objects with role and tags. Supported
    roles: background, character, prop, animation. A missing asset becomes a Flow
    prompt request; it is not replaced by a static image or a paid provider.
    """
    if not isinstance(script, dict) or not isinstance(script.get("scenes"), list) or not script["scenes"]:
        raise SceneAssetWorkflowError("script must contain a non-empty scenes list")
    root = Path(assets_root).expanduser().resolve()
    shared_root_value = shared_assets_root or os.environ.get("UNTRACED_SHARED_ASSET_ROOT")
    shared_root = Path(shared_root_value).expanduser().resolve() if shared_root_value else None
    images, clips = _load_catalog(root, shared_root)
    if include_user_drive_assets:
        if not user_confirms_drive_asset_rights:
            raise SceneAssetWorkflowError(
                "Drive assets are private user-supplied files with unverified license terms. "
                "Set user_confirms_drive_asset_rights=True only after confirming you own them "
                "or have permission for the intended commercial use."
            )
        if drive_assets_root is None:
            raise SceneAssetWorkflowError("drive_assets_root is required when including Drive assets")
        images.extend(_load_drive_library(drive_assets_root))
    downloads_enabled = bool(script.get("allow_download_fallback", False)) if allow_download_fallback is None else bool(allow_download_fallback)
    resolved_scenes = []
    flow_requests = []
    engine_motion_jobs = []
    asset_fallbacks = []
    remote_handoffs = []
    attribution = set()
    for index, scene in enumerate(script["scenes"], 1):
        if not isinstance(scene, dict):
            raise SceneAssetWorkflowError(f"scene {index} must be an object")
        needs = scene.get("assets_needed")
        if not isinstance(needs, list) or not needs:
            raise SceneAssetWorkflowError(f"scene {index} must declare assets_needed; do not guess from script prose")
        resolved = []
        for need_index, need in enumerate(needs, 1):
            if not isinstance(need, dict):
                raise SceneAssetWorkflowError(f"scene {index} asset requirement {need_index} must be an object")
            role = str(need.get("role", ""))
            tags = need.get("tags")
            if role not in {"background", "character", "prop", "animation"} or not isinstance(tags, list) or not tags:
                raise SceneAssetWorkflowError(f"scene {index} requirement {need_index} needs a supported role and non-empty tags")
            if role == "animation":
                candidate = _best(clips, [str(tag) for tag in tags])
                if candidate:
                    if candidate.get("attribution_required") and candidate.get("attribution_text"):
                        attribution.add(candidate["attribution_text"])
                    resolved.append({
                    "role": role,
                    "source": "user_drive_library" if candidate.get("library_scope") == "user_drive" else "licensed_bundle",
                    "asset": candidate,
                })
                else:
                    # Animation gaps are generated by the owned 2D engine, never by Google Flow.
                    job = {
                        "job_id": f"scene-{index:03d}-motion-{need_index:02d}",
                        "provider": "untraced_2d_engine",
                        "status": "queued_for_engine",
                        "scene_number": index,
                        "character_id": need.get("character_id") or need.get("character_reference_id"),
                        "motion_type": str(need.get("motion_type", "custom")),
                        "duration_seconds": need.get("duration_seconds", scene.get("duration_seconds", 3)),
                        "fps": int(script.get("fps", 24)),
                        "motion_brief": str(need.get("motion_brief", "")),
                        "required_parts": need.get("required_parts", ["body", "head", "arms", "legs"]),
                        "keyframe_requirements": need.get("keyframe_requirements", []),
                        "scene_description": str(scene.get("description", "")),
                    }
                    engine_motion_jobs.append(job)
                    resolved.append({"role": role, "source": "engine_motion_queue", "job_id": job["job_id"]})
                continue
            expected = {
                "background": "background_candidate",
                "character": "character_or_animation_candidate",
                "prop": "image_candidate",
            }[role]
            pool = [item for item in images if item.get("role") == expected]
            candidate = _best(pool, [str(tag) for tag in tags])
            if not candidate and (downloads_enabled or need.get("remote_result")):
                keywords = [str(tag) for tag in tags]
                keywords.extend(re.findall(r"[a-z0-9]+", str(scene.get("description", "")).lower()))
                try:
                    fallback = route_asset_delivery(
                        need.get("remote_result"),
                        need.get("candidate_pages"),
                        root / "bundles",
                        scene_keywords=keywords,
                        allow_download_fallback=downloads_enabled,
                        required_role=role,
                        required_tags=tags,
                    )
                except Exception as exc:
                    fallback = {"status": "fallback_discovery_failed", "reason": str(exc)[:500]}
                asset_fallbacks.append({
                    "scene_number": index, "role": role, "tags": [str(tag) for tag in tags],
                    "result": fallback,
                })
                if fallback.get("status") == "downloaded_imported":
                    images, clips = _load_catalog(root, shared_root)
                    if include_user_drive_assets and drive_assets_root is not None:
                        images.extend(_load_drive_library(drive_assets_root))
                    pool = [item for item in images if item.get("role") == expected]
                    candidate = _best(pool, [str(tag) for tag in tags])
                elif fallback.get("status") == "remote_ready":
                    handoff = {
                        "scene_number": index, "role": role,
                        "url": fallback.get("url"),
                        "status": "waiting_for_remote_renderer",
                        "reason": "Remote embedding is permitted, but the current native renderer cannot consume third-party streams directly.",
                    }
                    remote_handoffs.append(handoff)
                    resolved.append({"role": role, "source": "remote_asset_handoff", "asset": handoff})
                    continue
            if candidate:
                if candidate.get("attribution_required") and candidate.get("attribution_text"):
                    attribution.add(candidate["attribution_text"])
                resolved.append({
                    "role": role,
                    "source": "user_drive_library" if candidate.get("library_scope") == "user_drive" else "licensed_bundle",
                    "asset": candidate,
                })
                continue
            request = {
                "request_id": f"scene-{index:03d}-image-{need_index:02d}",
                "provider": "google_flow",
                "status": "queued_waiting_for_zero_credit_image_access",
                "cost_policy": "zero_credit_only",
                "scene_number": index,
                "role": role,
                "tags": [str(tag) for tag in tags],
                "scene_description": str(scene.get("description", "")),
                "visual_style": str(script.get("visual_style", "consistent 2D anime")),
                "aspect_ratio": str(script.get("aspect_ratio", "9:16")),
                "character_reference_id": need.get("character_reference_id"),
                "prompt": (
                    f"Create one still {role} image for scene {index} of a {script.get('story_type', 'story')}. "
                    f"Scene: {scene.get('description', '')}. Required visual details: {', '.join(map(str, tags))}. "
                    f"Style: {script.get('visual_style', 'consistent 2D anime')}. "
                    "This is a still image only, not a video or animation. "
                    "Maintain supplied canonical character references. Do not add captions, logos, or unrelated characters."
                ),
            }
            flow_requests.append(request)
            resolved.append({"role": role, "source": "google_flow_image_queue", "request_id": request["request_id"]})
        resolved_scenes.append({
            "scene_number": index, "description": str(scene.get("description", "")),
            "assets": resolved,
            "status": "ready" if all(item["source"] in {"licensed_bundle", "user_drive_library"} for item in resolved)
                else ("waiting_for_remote_renderer" if any(item["source"] == "remote_asset_handoff" for item in resolved)
                      else ("waiting_for_flow" if any(item["source"] == "google_flow_image_queue" for item in resolved) else "waiting_for_engine")),
        })
    return {
        "schema_version": 2, "strategy": "shared_project_and_explicit_user_drive_assets_remote_first_opt_in_download_fallback_then_free_gap_queue",
        "scene_count": len(resolved_scenes), "resolved_scenes": resolved_scenes,
        "flow_requests": flow_requests, "engine_motion_jobs": engine_motion_jobs,
        "asset_fallbacks": asset_fallbacks, "remote_handoffs": remote_handoffs,
        "attribution": sorted(attribution),
        "render_ready": not flow_requests and not engine_motion_jobs and not remote_handoffs,
        "notes": [
            "Only exact-license, hash-verified assets from approved project or shared-vault bundle manifests are automatically reused.",
            "Private Drive library images are considered only when include_user_drive_assets and user_confirms_drive_asset_rights are explicitly enabled; their license remains recorded as USER_SUPPLIED_UNVERIFIED and is not represented as independently verified.",
            "Drive still images can satisfy background/character-reference/prop image needs, but never animation-clip needs; missing character motion remains queued for the owned 2D engine.",
            "The optional shared_assets_root is read-only and allows backgrounds, props, character artwork and approved animation clips to be reused across projects.",
            "Animation clips must have explicit QC-approved frame lists and FPS in their bundle manifest.",
            "Google Flow is still-image-only; no video or animation generation is ever requested.",
            "Flow image requests are held until an explicitly zero-credit/free route is available; the planner never spends credits or starts paid generation.",
            "Missing motion clips are queued for the owned UNTRACED 2D engine, which must author rig keyframes and render the animation.",
            "Missing still assets can use explicitly permitted remote references; public pack discovery and ZIP download happen only when allow_download_fallback is explicitly enabled.",
            "Imported packs must match the requested role/tags, pass exact license/hash checks, and still pass visual-style/identity QC before production.",
            "Remote references are not marked render-ready unless the current renderer can consume them; unsupported remote streams become explicit handoffs.",
            "Missing still images may use Google Flow only when it can be accessed without consuming credits; otherwise they remain queued for a free approved asset or image source.",
            "No paid image provider or slideshow fallback is used.",
        ],
    }
