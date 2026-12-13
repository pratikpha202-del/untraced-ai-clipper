"""Local Google Flow connector: generate scene images and upload them to R2.

Run this on a desktop that has Google Chrome, Node.js, and @swissmarley/gflow-cli.
Google authentication stays in the local Chrome profile. Only generated image files
and a manifest are uploaded to the configured R2 bucket.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path
from typing import Callable

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def read_manifest(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        raise ValueError("Manifest must contain a scenes array.")
    project_id = str(data.get("project_id", "")).strip()
    supported_ratios = {"9:16", "16:9"}
    if data.get("aspect_ratio") is not None and str(data["aspect_ratio"]) not in supported_ratios:
        raise ValueError("Manifest aspect_ratio must be 9:16 or 16:9.")
    if "aspect_ratios" in data:
        ratios = data["aspect_ratios"]
        if not isinstance(ratios, list) or not ratios or any(str(ratio) not in supported_ratios for ratio in ratios):
            raise ValueError("Manifest aspect_ratios must be a non-empty list containing only 9:16 and/or 16:9.")
        if len(set(ratios)) != len(ratios):
            raise ValueError("Manifest aspect_ratios must not contain duplicates.")
    if not project_id or "/" in project_id or "\\" in project_id:
        raise ValueError("Manifest project_id is missing or invalid.")
    for scene in data["scenes"]:
        if not isinstance(scene, dict) or not str(scene.get("prompt", "")).strip():
            raise ValueError("Every scene must contain a non-empty prompt.")
        if scene.get("aspect_ratio") is not None and str(scene["aspect_ratio"]) not in supported_ratios:
            raise ValueError(f"Scene {scene.get('scene', '?')} aspect_ratio must be 9:16 or 16:9.")
        if "aspect_ratios" in scene:
            ratios = scene["aspect_ratios"]
            if not isinstance(ratios, list) or not ratios or any(str(ratio) not in supported_ratios for ratio in ratios):
                raise ValueError(f"Scene {scene.get('scene', '?')} aspect_ratios must contain only 9:16 and/or 16:9.")
        filename = Path(str(scene.get("filename", ""))).name
        if not filename or Path(filename).suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError("Every scene must have a supported image filename.")
    return data





def _requested_ratios(data: dict, scene: dict) -> list[str]:
    """Return the requested native image variants; new scenes get Reels + landscape."""
    ratios = scene.get("aspect_ratios") or data.get("aspect_ratios")
    if ratios is None:
        single = scene.get("aspect_ratio") or data.get("aspect_ratio")
        ratios = [single] if single else ["9:16", "16:9"]
    if not isinstance(ratios, list) or not ratios:
        raise ValueError("At least one Flow image aspect ratio is required.")
    normalized = [str(ratio) for ratio in ratios]
    if len(set(normalized)) != len(normalized) or any(ratio not in {"9:16", "16:9"} for ratio in normalized):
        raise ValueError("Flow image variants support unique 9:16 and/or 16:9 ratios only.")
    return normalized


def _variant_filename(filename: str, ratio: str) -> str:
    path = Path(filename).name
    suffix = "9x16" if ratio == "9:16" else "16x9"
    return f"{Path(path).stem}_{suffix}{Path(path).suffix.lower()}"


def _character_description(character: dict) -> str:
    fields = ("name", "age_range", "role", "face_and_hair", "body_and_posture",
              "fixed_costume", "distinctive_details", "personality_and_expression")
    return ". ".join(
        f"{label.replace('_', ' ')}: {str(character.get(label, '')).strip()}"
        for label in fields if str(character.get(label, "")).strip()
    )


def _flow_character_name(project_id: str, character: dict) -> str:
    raw = str(character.get("id") or character.get("name") or "character")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_")[:28] or "character"
    project = re.sub(r"[^A-Za-z0-9_-]+", "_", project_id).strip("_")[-20:]
    return f"ut_{project}_{safe}"[:64]


def _scene_flow_characters(scene: dict, character_map: dict) -> list[str]:
    references = scene.get("characters") or []
    names = []
    for reference in references:
        key = str(reference.get("id") or reference.get("name") or "") if isinstance(reference, dict) else str(reference)
        if key in character_map:
            names.append(character_map[key])
    return list(dict.fromkeys(names))


def _ensure_flow_characters(data: dict, profile: str, gflow_command: str, run: Callable) -> dict:
    """Create each bible character once in the matching Flow project."""
    bible = data.get("character_bible") or data.get("production", {}).get("character_bible") or {}
    characters = bible.get("characters") or []
    if not characters:
        return {}
    project_id = str(data["project_id"])
    saved = data.setdefault("flow_characters", {})
    mapping = {}
    for character in characters:
        if not isinstance(character, dict):
            continue
        character_id = str(character.get("id") or character.get("name") or "").strip()
        description = _character_description(character)
        if not character_id or not description:
            raise ValueError("Each Flow character needs an id/name and a detailed character description.")
        flow_name = str(saved.get(character_id) or _flow_character_name(project_id, character))
        if not saved.get(character_id):
            command = [gflow_command, "character", "create", "--name", flow_name,
                       "--prompt", description, "--project", project_id,
                       "--profile", profile, "--headed"]
            completed = run(command, check=False, capture_output=True, text=True)
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "Flow character creation failed").strip()
                raise RuntimeError(f"Could not create Flow reference for {character_id}: {detail[-1000:]}")
            saved[character_id] = flow_name
        mapping[character_id] = flow_name
    return mapping


def _image_files(folder: Path) -> list[Path]:
    return sorted(
        (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES),
        key=lambda p: p.stat().st_mtime,
    )


def run_scene(
    scene: dict,
    project_id: str,
    image_root: Path,
    profile: str,
    gflow_command: str = "gflow",
    run: Callable = subprocess.run,
    flow_characters: list[str] | None = None,
    flow_project: str | None = None,
    aspect_ratio: str = "9:16",
) -> tuple[Path, str]:
    """Generate one image in Flow, copy it to the canonical project filename, upload it."""
    if aspect_ratio not in {"9:16", "16:9"}:
        raise ValueError("Flow scene aspect ratio must be 9:16 or 16:9.")
    scene_number = int(scene["scene"])
    scene_id = f"scene-{scene_number:03d}"
    # Import lazily so --help and manifest validation work without app dependencies.
    from services.storage import storage_configured, upload_file

    if not storage_configured():
        raise RuntimeError(
            "R2 is not configured. Set R2_ENDPOINT_URL, R2_BUCKET, "
            "R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY locally; no Flow quota was used."
        )

    run_root = image_root / "_gflow_runs"
    run_root.mkdir(parents=True, exist_ok=True)
    target = image_root / Path(str(scene["filename"])).name
    target.parent.mkdir(parents=True, exist_ok=True)

    # A fresh output folder prevents an old PNG from being mistaken for this run's result.
    with tempfile.TemporaryDirectory(prefix=f"{scene_id}_", dir=run_root) as temp_output:
        command = [
            gflow_command, "image",
            "--id", scene_id,
            "--prompt", (str(scene["prompt"]) + (". Avoid: " + str(scene.get("negative_prompt", "")).strip() if str(scene.get("negative_prompt", "")).strip() else "")),
            "--model", "Nano Banana 2",
            "--ratio", aspect_ratio,
            "--outputs", "1",
            "--out", temp_output,
            "--profile", profile,
            "--timeout", "900",
            "--headed",
        ]
        if flow_project:
            command.extend(["--project", flow_project])
        if flow_characters:
            command.extend(["--character", *flow_characters])
        completed = run(command, check=False, capture_output=True, text=True)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "gflow command failed").strip()
            raise RuntimeError(f"{scene_id}: {detail[-1200:]}")

        outputs = _image_files(Path(temp_output))
        if len(outputs) != 1:
            raise RuntimeError(
                f"{scene_id}: expected exactly one downloaded image, found {len(outputs)}."
            )
        shutil.copy2(outputs[0], target)

    object_key = f"projects/{project_id}/flow_images/{target.name}"
    upload_file(str(target), object_key)
    return target, object_key




def process_manifest(
    manifest_path: Path,
    profile: str = "default",
    max_scenes: int | None = None,
    gflow_command: str = "gflow",
) -> dict:
    """Generate and persist Flow scene stills only; video generation is not supported here."""
    data = read_manifest(manifest_path)
    project_folder = manifest_path.parent
    image_root = project_folder / "flow_images"
    image_root.mkdir(parents=True, exist_ok=True)

    from services.storage import storage_configured
    if not storage_configured():
        raise RuntimeError(
            "R2 is not configured. Configure the existing R2 settings locally before "
            "generating images, so completed assets can be uploaded automatically."
        )

    pending = []
    for scene in data["scenes"]:
        requested = _requested_ratios(data, scene)
        variants = dict(scene.get("image_variants") or {})
        # Preserve legacy images created before dual-ratio support. The old connector
        # hard-coded 16:9, so never regenerate that saved file.
        if not variants and scene.get("image_key"):
            legacy_ratio = str(scene.get("aspect_ratio") or data.get("aspect_ratio") or "16:9")
            if legacy_ratio in {"9:16", "16:9"}:
                variants[legacy_ratio] = {
                    "image_key": scene["image_key"],
                    "filename": scene.get("local_filename") or Path(scene["filename"]).name,
                    "legacy_preserved": True,
                }
                scene["image_variants"] = variants
        if all(ratio in variants for ratio in requested):
            scene["status"] = "uploaded"
            primary = variants.get("9:16") or next(iter(variants.values()))
            scene["image_key"] = primary["image_key"]
            scene["local_filename"] = primary["filename"]
        else:
            pending.append(scene)
    if max_scenes is not None:
        if max_scenes < 1:
            raise ValueError("--max-scenes must be at least 1.")
        pending = pending[:max_scenes]

    doctor = subprocess.run(
        [gflow_command, "doctor", "--profile", profile],
        check=False, capture_output=True, text=True,
    )
    if doctor.returncode != 0:
        detail = (doctor.stderr or doctor.stdout or "Flow browser session is not ready").strip()
        raise RuntimeError(
            "Google Flow is not ready. Run gflow auth login, complete sign-in in the "
            "ordinary Chrome window, then run gflow doctor. " + detail[-1200:]
        )

    failures = []
    try:
        character_map = _ensure_flow_characters(data, profile, gflow_command, subprocess.run)
        manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        raise RuntimeError(f"Flow character setup failed before image generation: {exc}") from exc

    for scene in pending:
        requested = _requested_ratios(data, scene)
        variants = dict(scene.get("image_variants") or {})
        for ratio in requested:
            if ratio in variants:
                continue
            try:
                variant_scene = {
                    **scene,
                    "filename": _variant_filename(scene["filename"], ratio),
                }
                local_path, object_key = run_scene(
                    variant_scene, data["project_id"], image_root, profile, gflow_command,
                    flow_characters=_scene_flow_characters(scene, character_map),
                    flow_project=data["project_id"],
                    aspect_ratio=ratio,
                )
                variants[ratio] = {"image_key": object_key, "filename": local_path.name}
                scene["image_variants"] = variants
                # Keep the original single-image fields for older consumers.
                primary = variants.get("9:16") or next(iter(variants.values()))
                scene["image_key"] = primary["image_key"]
                scene["local_filename"] = primary["filename"]
                scene.pop("error", None)
            except Exception as exc:
                scene["error"] = f"{type(exc).__name__}: {exc}"
                failures.append({"scene": scene.get("scene"), "ratio": ratio, "error": scene["error"]})
                break
            finally:
                scene["status"] = "uploaded" if all(ratio in variants for ratio in requested) else ("partial" if variants else "failed")
                manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    uploaded = sum(1 for scene in data["scenes"] if scene.get("status") == "uploaded")
    data["status"] = "images_uploaded" if uploaded == len(data["scenes"]) else "images_partial"
    data["cloud_manifest_key"] = f"projects/{data['project_id']}/flow_connector_manifest.json"

    from services.storage import upload_file
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    upload_file(str(manifest_path), data["cloud_manifest_key"])
    return {
        "project_id": data["project_id"],
        "uploaded": uploaded,
        "total": len(data["scenes"]),
        "variants_uploaded": sum(len(scene.get("image_variants") or {}) for scene in data["scenes"]),
        "failures": failures,
        "manifest_key": data["cloud_manifest_key"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Flow scene images and upload them to R2.")
    parser.add_argument("manifest", type=Path, help="Path to the Studio project.json")
    parser.add_argument("--profile", default="default", help="Local gflow Chrome profile")
    parser.add_argument("--max-scenes", type=int, help="Process only the first N pending scenes (test run)")
    parser.add_argument("--gflow-command", default="gflow", help="gflow executable name/path")
    parser.add_argument("--animate-scenes", action="store_true", help="Generate image-to-video clips from uploaded Flow stills; uses Flow video credits.")
    parser.add_argument("--video-model", default="Omni Flash", help="Flow video model (default: Omni Flash)")
    parser.add_argument("--video-duration", type=int, choices=(4, 6, 8, 10), default=8)
    parser.add_argument("--video-ratio", choices=("16:9", "9:16"), default="16:9")
    parser.add_argument("--max-video-scenes", type=int, help="Limit video generation to the first N pending scenes")
    args = parser.parse_args()

    try:
        result = process_manifest(
            args.manifest, args.profile, args.max_scenes, args.gflow_command,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["failures"] else 0
    except Exception as exc:
        print(f"Flow connector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
