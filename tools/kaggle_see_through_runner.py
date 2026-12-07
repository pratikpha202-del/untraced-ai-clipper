"""Kaggle GPU adapter for the open-source See-through anime layer decomposer.

This is an experimental preprocessing stage. It exports semantic PSD layers but
intentionally does not claim that those layers are a validated 16-part UNTRACED rig.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
SEE_THROUGH_REPO = "https://github.com/shitagaki-lab/see-through.git"


def run(command: list[str], *, cwd: Path | None = None) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=str(cwd) if cwd else None, check=True)


def validate_resolution(resolution: int) -> int:
    if resolution not in (768, 896, 1024, 1280):
        raise ValueError("resolution must be one of 768, 896, 1024, or 1280")
    return resolution


def check_gpu(min_free_gib: float = 9.0) -> dict:
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError("PyTorch is missing; run this inside a Kaggle GPU notebook.") from exc
    if not torch.cuda.is_available():
        raise RuntimeError("No CUDA GPU is available. Enable GPU accelerator in Kaggle settings.")
    props = torch.cuda.get_device_properties(0)
    free_bytes, total_bytes = torch.cuda.mem_get_info(0)
    free_gib = free_bytes / (1024 ** 3)
    total_gib = total_bytes / (1024 ** 3)
    if free_gib < min_free_gib:
        raise RuntimeError(
            f"GPU has only {free_gib:.1f} GiB free; See-through group-offload needs "
            f"about 10 GiB at 1280px. Free memory or restart the Kaggle session."
        )
    return {
        "device": props.name,
        "total_vram_gib": round(total_gib, 2),
        "free_vram_gib": round(free_gib, 2),
        "torch_version": torch.__version__,
    }


def install_see_through(repo_dir: Path) -> None:
    if not repo_dir.exists():
        run(["git", "clone", "--depth", "1", SEE_THROUGH_REPO, str(repo_dir)])
    # Kaggle images ship with CUDA-enabled PyTorch. Keep the runtime's compatible
    # torch build and install the upstream repository's remaining pinned packages.
    requirements = repo_dir / "requirements.txt"
    lines = requirements.read_text(encoding="utf-8").splitlines()
    filtered = [
        line for line in lines
        if not line.strip().startswith(("torch==", "torchvision==", "torchaudio=="))
    ]
    temporary = repo_dir / "requirements-kaggle.txt"
    temporary.write_text("\n".join(filtered) + "\n", encoding="utf-8")
    run([sys.executable, "-m", "pip", "install", "-r", str(temporary)], cwd=repo_dir)
    assets = repo_dir / "assets"
    common_assets = repo_dir / "common" / "assets"
    if not assets.exists() and common_assets.exists():
        assets.symlink_to(common_assets, target_is_directory=True)


def export_psd_layers(psd_path: Path, layer_dir: Path) -> list[dict]:
    from PIL import Image
    from psd_tools import PSDImage

    psd = PSDImage.open(psd_path)
    canvas_size = tuple(psd.size)
    layer_dir.mkdir(parents=True, exist_ok=True)
    exported: list[dict] = []
    for index, layer in enumerate(psd.descendants()):
        if layer.is_group() or not getattr(layer, "visible", True):
            continue
        name = str(layer.name or f"layer_{index:02d}").strip()
        image = layer.topil()
        if image is None:
            continue
        rgba = image.convert("RGBA")
        canvas = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
        left = int(getattr(layer, "left", 0) or 0)
        top = int(getattr(layer, "top", 0) or 0)
        canvas.alpha_composite(rgba, (left, top))
        safe_name = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip()
        safe_name = safe_name.replace(" ", "_") or f"layer_{index:02d}"
        filename = f"{index:02d}_{safe_name}.png"
        destination = layer_dir / filename
        canvas.save(destination, format="PNG", optimize=True)
        exported.append({
            "index": index,
            "name": name,
            "filename": filename,
            "left": left,
            "top": top,
            "width": rgba.width,
            "height": rgba.height,
            "visible": bool(getattr(layer, "visible", True)),
        })
    if not exported:
        raise RuntimeError(f"No visible raster layers could be extracted from {psd_path.name}.")
    return exported


def process(input_dir: Path, output_dir: Path, resolution: int = 1024) -> dict:
    validate_resolution(resolution)
    gpu = check_gpu()
    images = sorted(
        path for path in input_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    if not images:
        raise RuntimeError(f"No PNG/JPG/WEBP character references found in {input_dir}.")
    output_dir.mkdir(parents=True, exist_ok=True)
    repo_dir = output_dir / "_see_through_source"
    install_see_through(repo_dir)
    results = []

    for source in images:
        stem = source.stem
        run_root = output_dir / stem
        run_root.mkdir(parents=True, exist_ok=True)
        local_source = run_root / source.name
        if source.resolve() != local_source.resolve():
            shutil.copy2(source, local_source)
        command = [
            sys.executable, "inference/scripts/inference_psd.py",
            "--srcp", str(local_source),
            "--save_dir", str(run_root / "layerdiff_output"),
            "--save_to_psd",
            "--tblr_split",
            "--group_offload",
            "--resolution", str(resolution),
            "--resolution_depth", "768",
            "--seed", "42",
        ]
        run(command, cwd=repo_dir)
        psd_path = run_root / "layerdiff_output" / f"{stem}.psd"
        if not psd_path.is_file() or psd_path.stat().st_size < 1024:
            raise RuntimeError(f"See-through did not produce a valid PSD for {stem}.")
        layers = export_psd_layers(psd_path, run_root / "layers")
        results.append({
            "character_reference": source.name,
            "psd": str(psd_path.relative_to(output_dir)),
            "layer_count": len(layers),
            "layers": layers,
            "status": "decomposition_ready_not_rig_ready",
        })

    manifest = {
        "schema_version": 1,
        "engine": "shitagaki-lab/see-through",
        "license": "Apache-2.0",
        "gpu": gpu,
        "resolution": resolution,
        "results": results,
        "rig_ready": False,
        "reason": (
            "See-through emits semantic layers; UNTRACED's existing 16-part rig requires "
            "an explicit anatomical mapping and independent visual QC before assembly."
        ),
        "paid_services_used": False,
        "existing_scene_images_modified": False,
    }
    (output_dir / "untraced_see_through_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("/kaggle/working/untraced_layers"))
    parser.add_argument("--resolution", type=int, default=1024)
    args = parser.parse_args()
    manifest = process(args.input_dir, args.output_dir, args.resolution)
    print(json.dumps({
        "status": "decomposition_ready_not_rig_ready",
        "characters": len(manifest["results"]),
        "layers": sum(item["layer_count"] for item in manifest["results"]),
        "output": str(args.output_dir),
        "gpu": manifest["gpu"],
    }, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
