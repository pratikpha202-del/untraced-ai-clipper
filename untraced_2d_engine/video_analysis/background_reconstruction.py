"""Conservative clean-plate reconstruction from pixels visible in sampled frames.

Assumes a locked, pixel-aligned camera and a static background. Pixels hidden
behind the person in every sample remain transparent and are never fabricated.
"""
from __future__ import annotations
import math
from pathlib import Path
from typing import Iterable
import numpy as np
from PIL import Image

class BackgroundReconstructionError(ValueError):
    """A clean plate cannot be reconstructed from the supplied samples."""

def reconstruct_background_plate(frame_paths: Iterable[str | Path],
                                 mask_paths: Iterable[str | Path],
                                 output_dir: str | Path, *,
                                 foreground_threshold: float = 0.25) -> dict[str, object]:
    """Average only confidently unmasked pixels into a transparent RGBA plate."""
    frames, masks = list(frame_paths), list(mask_paths)
    if len(frames) < 2 or len(frames) != len(masks):
        raise BackgroundReconstructionError("at least two matching frames and masks are required")
    if not math.isfinite(foreground_threshold) or not 0.0 < foreground_threshold < 1.0:
        raise BackgroundReconstructionError("foreground_threshold must be between 0 and 1")
    total = weight_total = expected_shape = None
    for index, (frame_path, mask_path) in enumerate(zip(frames, masks)):
        try:
            with Image.open(frame_path) as im:
                im.load()
                rgb = np.asarray(im.convert("RGB"), dtype=np.float32)
            with Image.open(mask_path) as im:
                im.load()
                alpha = np.asarray(im.convert("L"), dtype=np.float32) / 255.0
        except Exception as exc:
            raise BackgroundReconstructionError(f"could not decode frame/mask {index}") from exc
        if alpha.shape != rgb.shape[:2]:
            raise BackgroundReconstructionError(f"frame/mask dimensions differ at sample {index}")
        if expected_shape is None:
            expected_shape = rgb.shape[:2]
            total = np.zeros((*expected_shape, 3), dtype=np.float64)
            weight_total = np.zeros(expected_shape, dtype=np.float64)
        elif rgb.shape[:2] != expected_shape:
            raise BackgroundReconstructionError("all sampled frames must have identical dimensions")
        weight = (alpha < foreground_threshold).astype(np.float64)
        total += rgb * weight[..., None]
        weight_total += weight
    covered = weight_total > 0
    plate_rgb = np.zeros_like(total, dtype=np.uint8)
    plate_rgb[covered] = np.clip(total[covered] / weight_total[covered, None], 0, 255).astype(np.uint8)
    coverage = np.where(covered, 255, 0).astype(np.uint8)
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    plate_path, coverage_path = root / "background_plate.png", root / "background_coverage.png"
    Image.fromarray(np.dstack((plate_rgb, coverage)), mode="RGBA").save(plate_path)
    Image.fromarray(coverage, mode="L").save(coverage_path)
    total_pixels, covered_pixels = int(covered.size), int(covered.sum())
    return {"plate_path": str(plate_path), "coverage_path": str(coverage_path),
            "coverage_ratio": round(covered_pixels / total_pixels, 6),
            "unobserved_pixel_count": total_pixels - covered_pixels,
            "assumption": "locked camera and static background",
            "unobserved_pixels": "transparent; manual reconstruction required"}
