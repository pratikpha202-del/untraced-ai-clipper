"""Local Google Flow connector: generate scene images and upload them to R2.

Run this on a desktop that has Google Chrome, Node.js, and @swissmarley/gflow-cli.
Google authentication stays in the local Chrome profile. Only generated image files
and a manifest are uploaded to the configured R2 bucket.
"""
from __future__ import annotations

import argparse
import json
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
            "--prompt", str(scene["prompt"]),
            "--model", "Nano Banana 2",
            "--ratio", "16:9",
            "--outputs", "1",
            "--out", temp_output,
            "--profile", profile,
            "--timeout", "900",
            "--headed",
        ]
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
    for scene in pending:
        try:
            local_path, object_key = run_scene(
                scene, data["project_id"], image_root, profile, gflow_command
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
    data["status"] = "images_uploaded" if uploaded == len(data["scenes"]) else "images_partial"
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
        "manifest_key": data["cloud_manifest_key"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Flow scene images and upload them to R2.")
    parser.add_argument("manifest", type=Path, help="Path to the Studio project.json")
    parser.add_argument("--profile", default="default", help="Local gflow Chrome profile")
    parser.add_argument("--max-scenes", type=int, help="Process only the first N pending scenes (test run)")
    parser.add_argument("--gflow-command", default="gflow", help="gflow executable name/path")
    args = parser.parse_args()

    try:
        result = process_manifest(args.manifest, args.profile, args.max_scenes, args.gflow_command)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["failures"] else 0
    except Exception as exc:
        print(f"Flow connector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
