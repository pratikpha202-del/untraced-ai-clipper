"""Universal, story-type-aware asset discovery for UNTRACED 2D projects.

This module creates a reusable project layout and indexes imported bundles only
when their licence manifest is approved and their file hashes still match.
Ambiguous asset matches are surfaced instead of silently choosing the wrong art.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

STORY_PRESETS = {
    "romantic": {"background": ["college", "cafe", "park", "rain", "street", "room"], "props": ["flower", "coffee", "bench", "umbrella"], "mood": "warm"},
    "college": {"background": ["college", "classroom", "campus", "corridor", "cafe"], "props": ["bag", "book", "desk", "bike"], "mood": "bright"},
    "horror": {"background": ["haunted", "dark", "forest", "abandoned", "hospital", "night", "room"], "props": ["door", "lantern", "fog", "blood"], "mood": "dark"},
    "suspense": {"background": ["night", "street", "forest", "room", "hospital", "alley"], "props": ["phone", "key", "flashlight", "door"], "mood": "tense"},
    "moral": {"background": ["home", "school", "street", "park", "village"], "props": ["book", "tree", "bench"], "mood": "natural"},
    "motivational": {"background": ["office", "city", "sunrise", "school", "gym"], "props": ["desk", "book", "laptop", "trophy"], "mood": "uplifting"},
    "comedy": {"background": ["home", "school", "street", "cafe", "park"], "props": ["chair", "phone", "bag", "cup"], "mood": "bright"},
}
ALIASES = {"romance": "romantic", "love": "romantic", "horror/suspense": "horror", "thriller": "suspense", "motivation": "motivational", "funny": "comedy"}
LAYOUT = (
    "assets/backgrounds", "assets/characters", "assets/props", "assets/sfx",
    "assets/music", "assets/fonts", "assets/bundles", "audio", "renders", "subtitles",
)


class UniversalAssetError(ValueError):
    """Raised when story type, asset provenance or asset selection is invalid."""


def normalize_story_type(value: Any) -> str:
    key = re.sub(r"\s+", " ", str(value or "").strip().lower())
    key = ALIASES.get(key, key)
    if key not in STORY_PRESETS:
        raise UniversalAssetError(f"unsupported story_type {value!r}; choose one of {', '.join(STORY_PRESETS)}")
    return key


def initialize_story_project(project_root: str | Path, *, overwrite: bool = False) -> dict[str, str]:
    """Create the common folders and a starter story manifest without deleting files."""
    root = Path(project_root).expanduser().resolve()
    for relative in LAYOUT:
        (root / relative).mkdir(parents=True, exist_ok=True)
    manifest = root / "story_manifest.json"
    if not manifest.exists():
        manifest.write_text(json.dumps({
            "schema_version": 1, "title": "New UNTRACED Story",
            "story_type": "romantic", "aspect_ratio": "9:16", "fps": 24,
            "asset_policy": "approved_licence_only",
            "characters": {}, "scenes": [],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"project_root": str(root), "story_manifest": str(manifest),
            "assets_root": str(root / "assets")}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_imported_bundle_assets(assets_root: str | Path, *, verify_hashes: bool = True) -> list[dict[str, Any]]:
    """Read imported bundle manifests and expose only approved, intact assets."""
    root = Path(assets_root).expanduser().resolve()
    records: list[dict[str, Any]] = []
    for manifest_path in sorted(root.glob("bundles/**/untraced_bundle_manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise UniversalAssetError(f"cannot read bundle manifest {manifest_path}: {exc}") from exc
        if manifest.get("license_status") != "approved":
            continue
        license_id = str(manifest.get("license_id", ""))
        if license_id not in {"CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "OGA-BY-3.0", "OGA-BY-4.0"}:
            raise UniversalAssetError(f"bundle {manifest.get('pack_id')} has a non-approved licence")
        bundle_root = manifest_path.parent.resolve()
        for item in manifest.get("files", []):
            relative = str(item.get("path", ""))
            path = (bundle_root / relative).resolve()
            if bundle_root not in path.parents or not path.is_file():
                raise UniversalAssetError(f"unsafe or missing imported asset: {relative}")
            if verify_hashes and _sha256(path) != item.get("sha256"):
                raise UniversalAssetError(f"asset hash changed; re-review licence/provenance: {relative}")
            if Path(relative).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}:
                continue
            records.append({
                "path": str(path), "relative_path": path.relative_to(root).as_posix(),
                "filename": Path(relative).name, "pack_id": manifest.get("pack_id"),
                "license_id": license_id, "attribution_required": bool(manifest.get("attribution_required")),
                "attribution_text": manifest.get("attribution_text", ""),
                "source_url": manifest.get("source_url", ""),
                "role_candidate": item.get("role_candidate", "image_candidate"),
                "tags": sorted(set(re.findall(r"[a-z0-9]+", relative.lower()))),
            })
    return records


def choose_story_asset(records: list[dict[str, Any]], story_type: str, role: str = "background",
                       *, required_tags: list[str] | None = None) -> dict[str, Any]:
    """Choose a unique best candidate by story-type tags; ties fail closed."""
    story = normalize_story_type(story_type)
    if role not in {"background", "props", "character_or_animation"}:
        raise UniversalAssetError(f"unsupported asset role: {role}")
    preset_tags = STORY_PRESETS[story].get(role, STORY_PRESETS[story].get("background", []))
    wanted = {str(tag).lower() for tag in (required_tags or preset_tags)}
    scored = []
    for record in records:
        candidate_role = record.get("role_candidate", "")
        if role == "background" and candidate_role != "background_candidate":
            continue
        if role == "character_or_animation" and candidate_role != "character_or_animation_candidate":
            continue
        if role == "props" and candidate_role != "image_candidate":
            continue
        haystack = set(record.get("tags") or [])
        score = len(wanted & haystack)
        if score:
            scored.append((score, record))
    if not scored:
        raise UniversalAssetError(f"no licensed {role} asset matches story type {story}; import or provide an explicit asset")
    best = max(score for score, _ in scored)
    matches = [record for score, record in scored if score == best]
    if len(matches) != 1:
        names = ", ".join(sorted(item["relative_path"] for item in matches[:8]))
        raise UniversalAssetError(f"ambiguous {role} match for {story} (score {best}): {names}; set an explicit asset path")
    return dict(matches[0])


def resolve_story_asset_plan(script: dict[str, Any], assets_root: str | Path) -> dict[str, Any]:
    """Resolve explicit paths and unique bundle candidates without rendering or guessing rigs."""
    if not isinstance(script, dict) or not isinstance(script.get("scenes"), list) or not script["scenes"]:
        raise UniversalAssetError("story manifest must contain a non-empty scenes list")
    story_type = normalize_story_type(script.get("story_type"))
    records = load_imported_bundle_assets(assets_root)
    resolved = []
    for index, raw in enumerate(script["scenes"], start=1):
        if not isinstance(raw, dict):
            raise UniversalAssetError(f"scene {index} must be an object")
        scene = dict(raw)
        scene_type = normalize_story_type(scene.get("story_type", story_type))
        if scene.get("background"):
            background = Path(str(scene["background"]))
            if background.is_absolute() or ".." in background.parts:
                raise UniversalAssetError(f"scene {index} background must be project-relative")
            candidate = Path(assets_root).expanduser().resolve() / background
            if not candidate.is_file():
                raise UniversalAssetError(f"scene {index} background not found: {background}")
            scene["resolved_background"] = str(candidate)
        else:
            scene["resolved_background"] = choose_story_asset(records, scene_type, "background")["path"]
        if scene.get("character"):
            character_id = str(scene["character"])
            if not re.fullmatch(r"[A-Za-z0-9_-]+", character_id):
                raise UniversalAssetError(f"scene {index} has unsafe character id")
            character_root = Path(assets_root).expanduser().resolve() / "characters" / character_id
            rig_manifest = character_root / "rig.json"
            if rig_manifest.is_file():
                scene["resolved_character_rig"] = str(rig_manifest)
            else:
                # A loose set of PNGs is not assumed to be a correctly aligned rig.
                required = ("body_idle.png", f"head_{scene.get('emotion', 'neutral')}.png")
                missing = [name for name in required if not (character_root / name).is_file()]
                if missing:
                    raise UniversalAssetError(
                        f"scene {index} character {character_id} lacks rig.json or required layers: {', '.join(missing)}"
                    )
                scene["resolved_character_assets"] = {
                    "body": str(character_root / "body_idle.png"),
                    "head": str(character_root / required[1]),
                }
        scene["story_type"] = scene_type
        resolved.append(scene)
    return {
        "schema_version": 1, "story_type": story_type,
        "aspect_ratio": script.get("aspect_ratio", "9:16"),
        "fps": script.get("fps", 24), "scenes": resolved,
        "asset_count": len(records),
        "attribution": sorted({item["attribution_text"] for item in records if item["attribution_required"] and item["attribution_text"]}),
        "notes": [
            "Bundle images are indexed only when their licence is approved and SHA-256 still matches.",
            "A rig.json is required for layered character assembly; body/head PNGs alone are not assumed to be aligned.",
            "Scene rendering remains the existing animation engine's responsibility; this plan is not a rendered video.",
        ],
    }
