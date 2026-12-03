"""Deterministic asset-based 2D scene renderer; no hosted AI or credit dependency."""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image

ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350)}


class EngineError(ValueError):
    """Invalid project data or unavailable local asset."""


def _number(value: Any, name: str, minimum: float | None = None) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise EngineError(f"{name} must be numeric") from exc
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise EngineError(f"{name} is outside its allowed range")
    return result


def _cover(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    width, height = size
    ratio = max(width / image.width, height / image.height)
    resized = image.resize((round(image.width * ratio), round(image.height * ratio)), Image.Resampling.LANCZOS)
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height)).convert("RGBA")


def _sample_motion(sprite: dict[str, Any], seconds: float) -> dict[str, float]:
    base = {key: _number(sprite.get(key, default), key) for key, default in
            (("x", 0), ("y", 0), ("scale", 1), ("rotation", 0), ("opacity", 1))}
    if base["scale"] <= 0 or not 0 <= base["opacity"] <= 1:
        raise EngineError("sprite scale must be positive and opacity must be between 0 and 1")
    keys = sprite.get("keyframes") or []
    if not keys:
        return base
    ordered = sorted(keys, key=lambda item: _number(item.get("time"), "keyframe time", 0))
    if seconds <= float(ordered[0]["time"]):
        return {**base, **{k: float(v) for k, v in ordered[0].items() if k in base}}
    for left, right in zip(ordered, ordered[1:]):
        t0, t1 = float(left["time"]), float(right["time"])
        if t0 <= seconds <= t1:
            amount = 0 if t1 == t0 else (seconds - t0) / (t1 - t0)
            values = dict(base)
            for key in base:
                if key in left or key in right:
                    a = float(left.get(key, base[key])); b = float(right.get(key, base[key]))
                    values[key] = a + (b - a) * amount
            return values
    return {**base, **{k: float(v) for k, v in ordered[-1].items() if k in base}}


def _draw_sprite(canvas: Image.Image, root: Path, sprite: dict[str, Any], seconds: float) -> None:
    asset = (root / str(sprite.get("asset", ""))).resolve()
    if root.resolve() not in asset.parents:
        raise EngineError("sprite asset must stay inside the project directory")
    if not asset.is_file():
        raise EngineError(f"sprite asset not found: {sprite.get('asset')}")
    state = _sample_motion(sprite, seconds)
    layer = Image.open(asset).convert("RGBA")
    width = max(1, round(layer.width * state["scale"]))
    height = max(1, round(layer.height * state["scale"]))
    layer = layer.resize((width, height), Image.Resampling.LANCZOS)
    if state["rotation"]:
        layer = layer.rotate(-state["rotation"], resample=Image.Resampling.BICUBIC, expand=True)
    if state["opacity"] < 1:
        alpha = layer.getchannel("A").point(lambda p: round(p * state["opacity"]))
        layer.putalpha(alpha)
    x = round(state["x"] - layer.width / 2)
    y = round(state["y"] - layer.height / 2)
    canvas.alpha_composite(layer, (x, y))


def render_project(project_file: str | Path, output_dir: str | Path, aspect: str = "9:16", fps: int | None = None) -> dict[str, Any]:
    """Render scene PNG frames from local reusable assets and a JSON timeline."""
    source = Path(project_file).resolve()
    root = source.parent
    if not source.is_file():
        raise EngineError(f"project JSON not found: {source}")
    try:
        project = json.loads(source.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EngineError(f"invalid project JSON: {exc}") from exc
    if aspect not in ASPECTS:
        raise EngineError("aspect must be 9:16, 16:9 or 4:5")
    width, height = ASPECTS[aspect]
    frame_rate = int(fps or project.get("fps", 24))
    if not 1 <= frame_rate <= 60:
        raise EngineError("fps must be between 1 and 60")
    scenes = project.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise EngineError("project must contain at least one scene")
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    frame_index = 0
    total_duration = 0.0
    for scene_number, scene in enumerate(scenes, start=1):
        duration = _number(scene.get("duration"), "scene duration", 0.001)
        bg_path = (root / str(scene.get("background", ""))).resolve()
        if root not in bg_path.parents or not bg_path.is_file():
            raise EngineError(f"background missing or outside project folder: {scene.get('background')}")
        background = _cover(Image.open(bg_path).convert("RGBA"), (width, height))
        sprites = scene.get("sprites") or []
        if not isinstance(sprites, list):
            raise EngineError("scene sprites must be a list")
        count = max(1, round(duration * frame_rate))
        for local_index in range(count):
            timestamp = local_index / frame_rate
            frame = background.copy()
            for sprite in sprites:
                _draw_sprite(frame, root, sprite, timestamp)
            frame.save(output / f"frame_{frame_index:06d}.png", optimize=True)
            frame_index += 1
        total_duration += duration
    return {"frames": frame_index, "fps": frame_rate, "duration": round(total_duration, 3),
            "width": width, "height": height, "aspect": aspect, "output_dir": str(output)}


def encode_video(frame_dir: str | Path, output_file: str | Path, fps: int = 24, ffmpeg: str = "ffmpeg") -> str:
    """Encode rendered PNG frames using a locally installed FFmpeg binary."""
    directory = Path(frame_dir).resolve()
    target = Path(output_file).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [ffmpeg, "-hide_banner", "-y", "-framerate", str(fps), "-i", str(directory / "frame_%06d.png"),
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)]
    subprocess.run(command, check=True, capture_output=True, text=True)
    if not target.is_file() or target.stat().st_size == 0:
        raise RuntimeError("FFmpeg did not create a valid MP4")
    return str(target)
