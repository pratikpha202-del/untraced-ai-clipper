"""Optional local MediaPipe person masks for sampled source frames."""
from __future__ import annotations
import math
from pathlib import Path
from typing import Any, Iterable
import numpy as np
from PIL import Image, ImageFilter

class SegmentationError(ValueError):
    """A source frame cannot produce a valid person segmentation mask."""

def segment_person_sequence(frame_paths: Iterable[str | Path], output_dir: str | Path, *,
                            segmenter: Any | None = None, threshold: float = 0.10,
                            blur_radius: float = 0.8) -> list[str]:
    """Write soft grayscale foreground-alpha PNGs; these are not clean plates."""
    paths = list(frame_paths)
    if len(paths) < 2:
        raise SegmentationError("at least two source frames are required")
    if not math.isfinite(threshold) or not 0.0 <= threshold < 1.0:
        raise SegmentationError("threshold must be in [0, 1)")
    if not math.isfinite(blur_radius) or blur_radius < 0 or blur_radius > 5:
        raise SegmentationError("blur_radius must be between 0 and 5")
    owns = segmenter is None
    if owns:
        try:
            import mediapipe as mp
            segmenter = mp.solutions.selfie_segmentation.SelfieSegmentation(model_selection=1)
        except (ImportError, AttributeError) as exc:
            raise SegmentationError("local MediaPipe Selfie Segmentation is unavailable") from exc
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    outputs = []
    try:
        for index, frame_path in enumerate(paths):
            source = Path(frame_path)
            if not source.is_file():
                raise SegmentationError(f"source frame {index} is missing")
            try:
                with Image.open(source) as opened:
                    opened.load()
                    rgb = np.asarray(opened.convert("RGB"))
            except Exception as exc:
                raise SegmentationError(f"source frame {index} cannot be decoded") from exc
            result = segmenter.process(rgb)
            mask = getattr(result, "segmentation_mask", None)
            if mask is None:
                raise SegmentationError(f"frame {index} has no segmentation mask")
            alpha = np.asarray(mask, dtype=np.float32)
            if alpha.shape != rgb.shape[:2] or not np.isfinite(alpha).all():
                raise SegmentationError(f"frame {index} has an invalid segmentation mask")
            alpha = np.clip(alpha, 0.0, 1.0)
            alpha[alpha < threshold] = 0.0
            matte = Image.fromarray(np.round(alpha * 255).astype(np.uint8), mode="L")
            if blur_radius:
                matte = matte.filter(ImageFilter.GaussianBlur(radius=blur_radius))
            destination = root / f"person_mask_{index:06d}.png"
            matte.save(destination, format="PNG")
            outputs.append(str(destination))
    finally:
        if owns and hasattr(segmenter, "close"):
            segmenter.close()
    return outputs
