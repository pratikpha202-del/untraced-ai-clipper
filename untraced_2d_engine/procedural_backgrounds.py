"""Local, deterministic background plates for owned UNTRACED scene rendering.

This is a free procedural art path, not an image-generation model. It creates a
separate environment plate from the approved scene description and never reuses
a flattened character-containing scene image as a background.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from .procedural_art import _background


class ProceduralBackgroundError(ValueError):
    """A local background plate could not be authored safely."""


def build_procedural_background_plate(
    description: str,
    output_path: str | Path,
    scene_id: str,
) -> dict[str, Any]:
    text = str(description or "").strip()
    identifier = str(scene_id or "").strip()
    if not text or not identifier:
        raise ProceduralBackgroundError("A scene description and stable scene ID are required.")
    destination = Path(output_path).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        _background(text, destination, identifier)
        with Image.open(destination) as image:
            image.verify()
        with Image.open(destination) as image:
            if image.size != (540, 960):
                raise ProceduralBackgroundError("Procedural background dimensions must be 540x960.")
            if image.convert("RGB").getextrema() == ((0, 0), (0, 0), (0, 0)):
                raise ProceduralBackgroundError("Procedural background is blank.")
    except ProceduralBackgroundError:
        raise
    except Exception as exc:
        raise ProceduralBackgroundError(f"Could not author background for {identifier}: {exc}") from exc
    return {
        "scene_id": identifier,
        "asset": str(destination),
        "width": 540,
        "height": 960,
        "provider": "local_procedural_art",
        "paid_services_allowed": False,
        "source_is_flattened_scene_image": False,
    }
