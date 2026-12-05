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
    if not project_id or "/" in project_id or "\\" in project_id:
        raise ValueError("Manifest project_id is missing or invalid.")
    for scene in data["scenes"]:
        if not isinstance(scene, dict) or not str(scene.get("prompt", "")).strip():
            raise ValueError("Every scene must contain a non-empty prompt.")
        filename = Path(str(scene.get("filename", ""))).name
        if not filename or Path(filename).suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError("Every scene must have a supported image filename.")
    return data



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
) -> tuple[Path, str]:
    """Generate one image in Flow, copy it to the canonical project filename, upload it."""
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
            "--ratio", "16:9",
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



def _video_files(folder: Path) -> list[Path]:
    return sorted(
        (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {".mp4", ".webm"}),
        key=lambda p: p.stat().st_mtime,
    )


def compile_motion_prompt(scene: dict) -> str:
    """Turn a storyboard scene into an image-to-video acting direction."""
    action = str(scene.get("motion_prompt") or scene.get("action") or "").strip()
    visual = str(scene.get("visual_description") or scene.get("prompt") or "").strip()
    emotion = str(scene.get("emotion") or "").strip()
    camera = str(scene.get("camera") or "").strip()
    continuity = str(scene.get("continuity_notes") or "").strip()
    beats = [f"Physical action: {action}" if action else "",
             f"Scene context: {visual}" if visual else "",
             f"Facial acting and emotion: {emotion}" if emotion else "",
             f"Camera direction: {camera}" if camera else "",
             f"Continuity: {continuity}" if continuity else ""]
    direction = " ".join(item for item in beats if item)
    if not direction:
        raise ValueError("Scene needs action, visual_description, or prompt for motion generation.")
    return (
        "Animate the supplied image as the exact first frame of a polished cinematic 2D anime shot. "
        "Create visible, natural character acting and purposeful physical motion, not a still-image "
        "zoom or slideshow. Preserve the original character face, eye design, hairstyle, outfit, "
        "body proportions, linework, colour palette, props and scene layout throughout the clip. "
        "Use smooth, anatomically believable movement with natural acceleration and deceleration, "
        "subtle secondary motion in hair and clothing, expressive but restrained facial movement, "
        "and stable clean 2D cel-shaded artwork. Keep the scene temporally coherent: no face or outfit "
        "morphing, no extra limbs, no flicker, no random objects, no sudden style changes. "
        + direction
    )


def run_scene_video(
    scene: dict,
    project_id: str,
    image_root: Path,
    profile: str,
    gflow_command: str = "gflow",
    run: Callable = subprocess.run,
    flow_characters: list[str] | None = None,
    flow_project: str | None = None,
    model: str = "Omni Flash",
    duration: int = 8,
    ratio: str = "16:9",
) -> tuple[Path, str]:
    """Animate an already-generated Flow still using Flow's first-frame video mode."""
    from services.storage import storage_configured, upload_file

    if not storage_configured():
        raise RuntimeError("R2 is not configured; refusing to generate a video that cannot be persisted.")
    if int(duration) not in {4, 6, 8, 10}:
        raise ValueError("Flow video duration must be 4, 6, 8, or 10 seconds.")
    if ratio not in {"16:9", "9:16"}:
        raise ValueError("Flow video ratio must be 16:9 or 9:16.")
    image_name = Path(str(scene.get("local_filename") or scene.get("filename") or "")).name
    source_image = image_root / image_name
    if not image_name or not source_image.is_file():
        raise FileNotFoundError(f"Uploaded Flow scene image is missing locally: {source_image}")
    scene_number = int(scene["scene"])
    scene_id = f"scene-{scene_number:03d}"
    target_root = image_root.parent / "flow_videos"
    target_root.mkdir(parents=True, exist_ok=True)
    run_root = target_root / "_gflow_runs"
    run_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=f"{scene_id}_", dir=run_root) as temp_output:
        command = [
            gflow_command, "video",
            "--id", f"{scene_id}-motion",
            "--prompt", compile_motion_prompt(scene),
            "--start-frame", str(source_image),
            "--model", str(model),
            "--ratio", ratio,
            "--duration", str(int(duration)),
            "--out", temp_output,
            "--profile", profile,
            "--timeout", "1800",
            "--headed",
        ]
        if flow_project:
            command.extend(["--project", flow_project])
        if flow_characters:
            command.extend(["--character", *flow_characters])
        completed = run(command, check=False, capture_output=True, text=True)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "gflow video command failed").strip()
            raise RuntimeError(f"{scene_id} image-to-video failed: {detail[-1200:]}")
        outputs = _video_files(Path(temp_output))
        if len(outputs) != 1:
            raise RuntimeError(f"{scene_id}: expected exactly one video, found {len(outputs)}.")
        if outputs[0].stat().st_size <= 0:
            raise RuntimeError(f"{scene_id}: Flow returned an empty video.")
        target = target_root / f"{scene_id}{outputs[0].suffix.lower()}"
        shutil.copy2(outputs[0], target)

    object_key = f"projects/{project_id}/flow_videos/{target.name}"
    upload_file(str(target), object_key)
    return target, object_key

def process_manifest(
    manifest_path: Path,
    profile: str = "default",
    max_scenes: int | None = None,
    gflow_command: str = "gflow",
    *,
    animate_scenes: bool = False,
    video_model: str = "Omni Flash",
    video_duration: int = 8,
    video_ratio: str = "16:9",
    max_video_scenes: int | None = None,
) -> dict:
    if animate_scenes:
        if int(video_duration) not in {4, 6, 8, 10}:
            raise ValueError("Flow video duration must be 4, 6, 8, or 10 seconds.")
        if video_ratio not in {"16:9", "9:16"}:
            raise ValueError("Flow video ratio must be 16:9 or 9:16.")
        if max_video_scenes is not None and max_video_scenes < 1:
            raise ValueError("--max-video-scenes must be at least 1.")
    data = read_manifest(manifest_path)
    project_folder = manifest_path.parent
    image_root = project_folder / "flow_images"
    image_root.mkdir(parents=True, exist_ok=True)

    # Refuse to spend Flow quota if cloud storage is not ready.
    from services.storage import storage_configured
    if not storage_configured():
        raise RuntimeError(
            "R2 is not configured. Configure the existing R2 settings locally before "
            "generating images, so completed assets can be uploaded automatically."
        )

    pending = [
        scene for scene in data["scenes"]
        if scene.get("status") != "uploaded" or not scene.get("image_key")
    ]
    if max_scenes is not None:
        if max_scenes < 1:
            raise ValueError("--max-scenes must be at least 1.")
        pending = pending[:max_scenes]

    # Validate the local Flow session before spending any generation quota.
    doctor = subprocess.run(
        [gflow_command, "doctor", "--profile", profile],
        check=False,
        capture_output=True,
        text=True,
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
        try:
            local_path, object_key = run_scene(
                scene, data["project_id"], image_root, profile, gflow_command,
                flow_characters=_scene_flow_characters(scene, character_map),
                flow_project=data["project_id"],
            )
            scene["status"] = "uploaded"
            scene["image_key"] = object_key
            scene["local_filename"] = local_path.name
            scene.pop("error", None)
        except Exception as exc:
            scene["status"] = "failed"
            scene["error"] = f"{type(exc).__name__}: {exc}"
            failures.append({"scene": scene.get("scene"), "error": scene["error"]})
        manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    uploaded = sum(1 for scene in data["scenes"] if scene.get("status") == "uploaded")
    video_failures = []
    videos_uploaded = sum(1 for scene in data["scenes"] if scene.get("video_status") == "uploaded" and scene.get("video_key"))
    if animate_scenes:
        video_pending = [
            scene for scene in data["scenes"]
            if scene.get("status") == "uploaded"
            and scene.get("image_key")
            and not (scene.get("video_status") == "uploaded" and scene.get("video_key"))
        ]
        if max_video_scenes is not None:
            video_pending = video_pending[:max_video_scenes]
        for scene in video_pending:
            try:
                video_path, video_key = run_scene_video(
                    scene, data["project_id"], image_root, profile, gflow_command,
                    flow_characters=_scene_flow_characters(scene, character_map),
                    flow_project=data["project_id"], model=video_model,
                    duration=video_duration, ratio=video_ratio,
                )
                scene["video_status"] = "uploaded"
                scene["video_key"] = video_key
                scene["video_filename"] = video_path.name
                scene.pop("video_error", None)
                videos_uploaded += 1
            except Exception as exc:
                scene["video_status"] = "failed"
                scene["video_error"] = f"{type(exc).__name__}: {exc}"
                video_failures.append({"scene": scene.get("scene"), "error": scene["video_error"]})
            manifest_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    data["status"] = "images_uploaded" if uploaded == len(data["scenes"]) else "images_partial"
    if animate_scenes:
        data["video_status"] = "videos_uploaded" if videos_uploaded == len(data["scenes"]) else "videos_partial"
    data["cloud_manifest_key"] = f"projects/{data['project_id']}/flow_connector_manifest.json"

    # Upload the status manifest last; Studio can use it as the completion signal.
    from services.storage import upload_file
    manifest_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    upload_file(str(manifest_path), data["cloud_manifest_key"])
    return {
        "project_id": data["project_id"],
        "uploaded": uploaded,
        "total": len(data["scenes"]),
        "failures": failures,
        "videos_uploaded": videos_uploaded,
        "videos_total": len(data["scenes"]),
        "video_failures": video_failures,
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
            animate_scenes=args.animate_scenes, video_model=args.video_model,
            video_duration=args.video_duration, video_ratio=args.video_ratio,
            max_video_scenes=args.max_video_scenes,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["failures"] or result["video_failures"] else 0
    except Exception as exc:
        print(f"Flow connector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
