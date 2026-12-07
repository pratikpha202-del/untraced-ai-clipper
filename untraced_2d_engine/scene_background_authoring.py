"""Offline, free-runtime scene background plate authoring.

The stage removes foreground people from QC-approved scene frames using injected
local segmentation and inpainting models (for example SAM/SAM2 + LaMa). It never
uses a paid API, never treats the flattened source frame as a clean background,
and never accepts an output without an independent visual-QC callback.

Model weights/runtime are supplied by the runner; this module itself performs
validation, durable per-scene checkpoints, resume, hashing and QC gating.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any, Callable

from PIL import Image


class SceneBackgroundAuthoringError(RuntimeError):
    """A scene background cannot be authored or safely accepted."""


Segmenter = Callable[[Image.Image, dict[str, Any]], Image.Image]
Inpainter = Callable[[Image.Image, Image.Image, dict[str, Any]], Image.Image]
BackgroundQC = Callable[[Image.Image, Image.Image, Image.Image, dict[str, Any]], dict[str, Any]]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def _scene_number(scene: dict[str, Any]) -> int:
    try:
        number = int(scene.get("scene"))
    except (TypeError, ValueError) as exc:
        raise SceneBackgroundAuthoringError("Every scene needs a positive integer scene number.") from exc
    if number < 1:
        raise SceneBackgroundAuthoringError("Scene number must be positive.")
    return number


def _validate_mask(mask: Image.Image, size: tuple[int, int], scene_number: int) -> Image.Image:
    if not isinstance(mask, Image.Image):
        raise SceneBackgroundAuthoringError(f"Scene {scene_number}: local segmenter did not return a PIL mask.")
    if mask.size != size:
        raise SceneBackgroundAuthoringError(f"Scene {scene_number}: foreground mask dimensions do not match source.")
    mask = mask.convert("L")
    pixels = mask.histogram()
    foreground = sum(pixels[1:])
    total = size[0] * size[1]
    ratio = foreground / total
    if not math.isfinite(ratio) or ratio < 0.002 or ratio > 0.70:
        raise SceneBackgroundAuthoringError(
            f"Scene {scene_number}: implausible foreground mask coverage ({ratio:.3%}); refusing unsafe inpaint."
        )
    return mask


def _validate_background(background: Image.Image, size: tuple[int, int], scene_number: int) -> Image.Image:
    if not isinstance(background, Image.Image) or background.size != size:
        raise SceneBackgroundAuthoringError(f"Scene {scene_number}: inpainted background dimensions are invalid.")
    output = background.convert("RGB")
    extrema = output.getextrema()
    # A constant mid-tone plate can be a valid result for a minimal/stylized
    # scene. Reject only degenerate all-black/all-white outputs here; visual QC
    # remains responsible for judging whether the reconstructed scene is useful.
    if not extrema or all((low, high) == (0, 0) for low, high in extrema) or all(
        (low, high) == (255, 255) for low, high in extrema
    ):
        raise SceneBackgroundAuthoringError(f"Scene {scene_number}: inpainted background is blank.")
    return output


def author_scene_background_plates(
    scenes: list[dict[str, Any]],
    output_dir: str | Path,
    *,
    segment_foreground: Segmenter,
    inpaint_background: Inpainter,
    visual_qc: BackgroundQC,
    min_qc_confidence: float = 0.90,
) -> dict[str, Any]:
    """Create resumable, QC-gated independent background plates for saved scenes.

    Each scene requires: scene (1-based), source_image (local path), and
    visual_description (approved scene description). The injected segmenter must
    return a union mask for all foreground characters/people; the inpainter must
    reconstruct the environment beneath it. visual_qc independently inspects
    source, mask and candidate background and must explicitly return status=pass
    with confidence >= min_qc_confidence.
    """
    if not isinstance(scenes, list) or not scenes:
        raise SceneBackgroundAuthoringError("A non-empty approved scene list is required.")
    if not callable(segment_foreground) or not callable(inpaint_background) or not callable(visual_qc):
        raise SceneBackgroundAuthoringError("Local segmentation, inpainting and independent visual-QC callbacks are required.")
    if not math.isfinite(float(min_qc_confidence)) or not 0.5 <= float(min_qc_confidence) <= 1:
        raise SceneBackgroundAuthoringError("min_qc_confidence must be between 0.5 and 1.0.")

    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "background_manifest.json"
    prior: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("scenes"), dict):
                prior = loaded["scenes"]
        except (OSError, json.JSONDecodeError):
            prior = {}

    seen: set[int] = set()
    records: dict[str, Any] = {}
    for scene in scenes:
        if not isinstance(scene, dict):
            raise SceneBackgroundAuthoringError("Every scene record must be an object.")
        number = _scene_number(scene)
        if number in seen:
            raise SceneBackgroundAuthoringError(f"Duplicate scene number {number}.")
        seen.add(number)
        description = str(scene.get("visual_description") or "").strip()
        source_path = Path(str(scene.get("source_image") or "")).expanduser()
        if not description or not source_path.is_file():
            raise SceneBackgroundAuthoringError(f"Scene {number}: approved description and local source image are required.")
        source_hash = _sha256(source_path)
        key = str(number)
        filename = f"scene_{number:04d}_background.png"
        destination = root / filename
        cached = prior.get(key) if isinstance(prior.get(key), dict) else {}
        if (destination.is_file() and cached.get("source_sha256") == source_hash
                and cached.get("background_sha256") == _sha256(destination)
                and cached.get("qc_status") == "passed"
                and float(cached.get("qc_confidence", 0)) >= float(min_qc_confidence)):
            records[key] = cached
            continue

        try:
            with Image.open(source_path) as opened:
                opened.load()
                source = opened.convert("RGB")
        except Exception as exc:
            raise SceneBackgroundAuthoringError(f"Scene {number}: cannot decode approved source image.") from exc

        try:
            mask = _validate_mask(segment_foreground(source.copy(), scene), source.size, number)
            candidate = _validate_background(inpaint_background(source.copy(), mask.copy(), scene), source.size, number)
            result = visual_qc(source.copy(), mask.copy(), candidate.copy(), scene)
        except SceneBackgroundAuthoringError:
            raise
        except Exception as exc:
            raise SceneBackgroundAuthoringError(f"Scene {number}: local authoring/QC model failed: {exc}") from exc

        if not isinstance(result, dict) or str(result.get("status", "")).lower() != "pass":
            raise SceneBackgroundAuthoringError(
                f"Scene {number}: independent background QC did not pass; source checkpoint preserved."
            )
        try:
            confidence = float(result.get("confidence"))
        except (TypeError, ValueError) as exc:
            raise SceneBackgroundAuthoringError(f"Scene {number}: QC confidence is missing or invalid.") from exc
        if not math.isfinite(confidence) or confidence < float(min_qc_confidence):
            raise SceneBackgroundAuthoringError(
                f"Scene {number}: background QC confidence {confidence!r} is below {min_qc_confidence:.2f}."
            )

        temporary = destination.with_suffix(".png.tmp")
        candidate.save(temporary, format="PNG")
        os.replace(temporary, destination)
        record = {
            "scene": number,
            "asset": filename,
            "source_sha256": source_hash,
            "background_sha256": _sha256(destination),
            "qc_status": "passed",
            "qc_confidence": confidence,
            "qc_report": result,
            "provider": "local_open_source_models",
        }
        records[key] = record
        _atomic_json(manifest_path, {
            "schema_version": 1,
            "authoring_mode": "offline_segment_and_inpaint",
            "slideshow_fallback": False,
            "scenes": records,
        })

    _atomic_json(manifest_path, {
        "schema_version": 1,
        "authoring_mode": "offline_segment_and_inpaint",
        "slideshow_fallback": False,
        "scenes": records,
    })
    return {
        "manifest": str(manifest_path),
        "scene_count": len(records),
        "qc_passed": sum(1 for item in records.values() if item.get("qc_status") == "passed"),
        "backgrounds": [dict(records[key]) for key in sorted(records, key=lambda value: int(value))],
        "slideshow_fallback": False,
    }
