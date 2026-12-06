"""Deterministic transparent PNG sequence support for the owned 2D renderer.

Frame paths are project-relative and are validated by the renderer's normal
project-root path guard. No network access or external asset download occurs here.
"""
from __future__ import annotations

import math
from typing import Any


class SpriteAnimationError(ValueError):
    """Invalid sprite-sequence timing or frame manifest."""


def sequence_frame_path(spec: dict[str, Any], seconds: float) -> str:
    """Return the frame path active at a scene timestamp.

    Example:
      {"frames": ["walk_001.png", "walk_002.png"], "fps": 12,
       "loop": True, "start_time": 0.25}
    Frames hold at the final image when loop=False. Before start_time, the
    first frame is shown. The renderer subsequently validates the path and
    composites its alpha channel like any other sprite asset.
    """
    if not isinstance(spec, dict):
        raise SpriteAnimationError("sprite animation must be an object")
    frames = spec.get("frames")
    if not isinstance(frames, list) or not frames:
        raise SpriteAnimationError("sprite animation requires a non-empty frames list")
    if any(not isinstance(path, str) or not path.strip() for path in frames):
        raise SpriteAnimationError("sprite animation frame paths must be non-empty strings")
    try:
        fps = float(spec.get("fps", 12))
        start = float(spec.get("start_time", 0))
        timestamp = float(seconds)
    except (TypeError, ValueError) as exc:
        raise SpriteAnimationError("sprite animation timing must be numeric") from exc
    if not math.isfinite(fps) or fps <= 0 or fps > 120:
        raise SpriteAnimationError("sprite animation fps must be in (0, 120]")
    if not math.isfinite(start) or start < 0 or not math.isfinite(timestamp) or timestamp < 0:
        raise SpriteAnimationError("sprite animation times must be finite and non-negative")
    frame_index = max(0, int(math.floor(max(0.0, timestamp - start) * fps + 1e-9)))
    if bool(spec.get("loop", True)):
        frame_index %= len(frames)
    else:
        frame_index = min(frame_index, len(frames) - 1)
    return frames[frame_index]
