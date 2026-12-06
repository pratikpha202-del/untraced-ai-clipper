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


def sprite_sheet_frame_box(spec: dict[str, Any], seconds: float, image_size: tuple[int, int]) -> tuple[int, int, int, int]:
    """Return a deterministic crop box for a grid-based PNG sprite sheet."""
    if not isinstance(spec, dict):
        raise SpriteAnimationError("sprite_sheet must be an object")
    try:
        columns = int(spec.get("columns"))
        rows = int(spec.get("rows"))
        fps = float(spec.get("fps", 12))
        start = float(spec.get("start_time", 0))
        timestamp = float(seconds)
        frame_count = int(spec.get("frame_count", rows * columns))
    except (TypeError, ValueError) as exc:
        raise SpriteAnimationError("sprite sheet grid and timing must be numeric") from exc
    width, height = image_size
    if columns <= 0 or rows <= 0 or columns > 256 or rows > 256:
        raise SpriteAnimationError("sprite sheet rows and columns must be in [1, 256]")
    if width <= 0 or height <= 0 or width % columns or height % rows:
        raise SpriteAnimationError("sprite sheet dimensions must divide evenly into its grid")
    if frame_count <= 0 or frame_count > rows * columns:
        raise SpriteAnimationError("sprite sheet frame_count exceeds its grid")
    if not math.isfinite(fps) or fps <= 0 or fps > 120:
        raise SpriteAnimationError("sprite sheet fps must be in (0, 120]")
    if not math.isfinite(start) or start < 0 or not math.isfinite(timestamp) or timestamp < 0:
        raise SpriteAnimationError("sprite sheet times must be finite and non-negative")
    frame_index = max(0, int(math.floor(max(0.0, timestamp - start) * fps + 1e-9)))
    if bool(spec.get("loop", True)):
        frame_index %= frame_count
    else:
        frame_index = min(frame_index, frame_count - 1)
    order = spec.get("order", "row_major")
    if order == "row_major":
        row, column = divmod(frame_index, columns)
    elif order == "column_major":
        column, row = divmod(frame_index, rows)
    else:
        raise SpriteAnimationError("sprite sheet order must be row_major or column_major")
    cell_width, cell_height = width // columns, height // rows
    return (column * cell_width, row * cell_height,
            (column + 1) * cell_width, (row + 1) * cell_height)
