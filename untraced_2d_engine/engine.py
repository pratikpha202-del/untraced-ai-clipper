"""Local-asset 2D renderer. No hosted AI generation or credit dependency."""
from __future__ import annotations
import json, math, subprocess
from pathlib import Path
from typing import Any
from PIL import Image

ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350)}

class EngineError(ValueError):
    """Invalid project data or missing local assets."""

def _num(value: Any, name: str, minimum: float | None = None) -> float:
    try: result = float(value)
    except (TypeError, ValueError) as exc: raise EngineError(f"{name} must be numeric") from exc
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise EngineError(f"{name} is outside its allowed range")
    return result

def _inside(root: Path, relative: str, label: str) -> Path:
    path = (root / relative).resolve()
    if root.resolve() not in path.parents:
        raise EngineError(f"{label} must stay inside the project folder")
    if not path.is_file(): raise EngineError(f"{label} not found: {relative}")
    return path

def _cover(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    w, h = size; ratio = max(w / image.width, h / image.height)
    resized = image.resize((round(image.width * ratio), round(image.height * ratio)), Image.Resampling.LANCZOS)
    left, top = (resized.width - w) // 2, (resized.height - h) // 2
    return resized.crop((left, top, left + w, top + h)).convert("RGBA")

def _motion(sprite: dict[str, Any], seconds: float) -> dict[str, float]:
    base = {k: _num(sprite.get(k, d), k) for k, d in (("x", 0), ("y", 0), ("scale", 1), ("rotation", 0), ("opacity", 1))}
    if base["scale"] <= 0 or not 0 <= base["opacity"] <= 1: raise EngineError("invalid sprite scale or opacity")
    keys = sprite.get("keyframes") or []
    if not keys: return base
    ordered = sorted(keys, key=lambda item: _num(item.get("time"), "keyframe time", 0))
    def values(item: dict[str, Any]) -> dict[str, float]:
        return {k: _num(item[k], k) for k in base if k in item}
    if seconds <= float(ordered[0]["time"]): return {**base, **values(ordered[0])}
    for left, right in zip(ordered, ordered[1:]):
        t0, t1 = float(left["time"]), float(right["time"])
        if t0 <= seconds <= t1:
            amount = 0 if t1 == t0 else (seconds - t0) / (t1 - t0); result = dict(base)
            for key in base:
                if key in left or key in right:
                    a, b = float(left.get(key, base[key])), float(right.get(key, base[key]))
                    result[key] = a + (b - a) * amount
            return result
    return {**base, **values(ordered[-1])}

def _character_asset(sprite: dict[str, Any], characters: dict[str, Any]) -> str:
    """Resolve a project-locked character expression to its registered local asset."""
    character_id = sprite.get("character_id")
    if character_id is None:
        return str(sprite.get("asset", ""))
    if not isinstance(character_id, str) or character_id not in characters:
        raise EngineError(f"unknown character_id: {character_id}")
    definition = characters[character_id]
    if not isinstance(definition, dict):
        raise EngineError(f"character {character_id} definition must be an object")
    assets = definition.get("expressions")
    if not isinstance(assets, dict) or not assets:
        raise EngineError(f"character {character_id} must define expression assets")
    expression = str(sprite.get("expression", "neutral"))
    if expression not in assets:
        raise EngineError(f"character {character_id} has no expression: {expression}")
    return str(assets[expression])


def _draw(canvas: Image.Image, root: Path, sprite: dict[str, Any], seconds: float, characters: dict[str, Any] | None = None) -> None:
    character_id = sprite.get("character_id")
    character_assets = (characters or {}).get(character_id, {}).get("expressions", {}) if character_id else {}
    asset_name = _character_asset(sprite, characters or {})
    states = sprite.get("states") or []
    if not isinstance(states, list): raise EngineError("sprite states must be a list")
    if states:
        ordered = sorted(states, key=lambda item: _num(item.get("time"), "state time", 0))
        active = ordered[0]
        for candidate in ordered:
            if _num(candidate.get("time"), "state time", 0) <= seconds: active = candidate
            else: break
        asset_name = str(active.get("asset", character_assets.get(str(active.get("expression")), asset_name) if sprite.get("character_id") else asset_name))
    asset = _inside(root, asset_name, "sprite asset")
    state = _motion(sprite, seconds); layer = Image.open(asset).convert("RGBA")
    size = (max(1, round(layer.width * state["scale"])), max(1, round(layer.height * state["scale"])))
    layer = layer.resize(size, Image.Resampling.LANCZOS)
    if state["rotation"]: layer = layer.rotate(-state["rotation"], resample=Image.Resampling.BICUBIC, expand=True)
    if state["opacity"] < 1:
        layer.putalpha(layer.getchannel("A").point(lambda p: round(p * state["opacity"])))
    # Clip sprites to the canvas before alpha compositing. Negative/off-screen
    # positions are valid for camera pans and partial entrances/exits.
    left = round(state["x"] - layer.width / 2)
    top = round(state["y"] - layer.height / 2)
    right, bottom = left + layer.width, top + layer.height
    dst_left, dst_top = max(0, left), max(0, top)
    dst_right, dst_bottom = min(canvas.width, right), min(canvas.height, bottom)
    if dst_left >= dst_right or dst_top >= dst_bottom: return
    crop = layer.crop((dst_left-left, dst_top-top, dst_right-left, dst_bottom-top))
    canvas.alpha_composite(crop, (dst_left, dst_top))

def render_project(project_file: str | Path, output_dir: str | Path, aspect: str = "9:16", fps: int | None = None) -> dict[str, Any]:
    source = Path(project_file).resolve(); root = source.parent
    if not source.is_file(): raise EngineError(f"project JSON not found: {source}")
    try: project = json.loads(source.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc: raise EngineError(f"invalid project JSON: {exc}") from exc
    if aspect not in ASPECTS: raise EngineError("aspect must be 9:16, 16:9 or 4:5")
    width, height = ASPECTS[aspect]; rate = int(fps or project.get("fps", 24))
    if not 1 <= rate <= 60: raise EngineError("fps must be between 1 and 60")
    characters = project.get("characters") or {}
    if not isinstance(characters, dict): raise EngineError("characters must be an object keyed by character_id")
    scenes = project.get("scenes")
    if not isinstance(scenes, list) or not scenes: raise EngineError("project must contain at least one scene")
    output = Path(output_dir).resolve(); output.mkdir(parents=True, exist_ok=True)
    index = 0; duration_total = 0.0
    for scene in scenes:
        duration = _num(scene.get("duration"), "scene duration", 0.001)
        bg = _inside(root, str(scene.get("background", "")), "background")
        background = _cover(Image.open(bg).convert("RGBA"), (width, height))
        sprites = scene.get("sprites") or []
        if not isinstance(sprites, list): raise EngineError("scene sprites must be a list")
        for local_frame in range(max(1, round(duration * rate))):
            frame = background.copy(); timestamp = local_frame / rate
            for sprite in sprites: _draw(frame, root, sprite, timestamp, characters)
            frame.save(output / f"frame_{index:06d}.png", optimize=True); index += 1
        duration_total += duration
    return {"frames": index, "fps": rate, "duration": round(duration_total, 3), "width": width,
            "height": height, "aspect": aspect, "output_dir": str(output)}

def encode_video(frame_dir: str | Path, output_file: str | Path, fps: int = 24, ffmpeg: str = "ffmpeg") -> str:
    directory = Path(frame_dir).resolve(); target = Path(output_file).resolve(); target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg, "-hide_banner", "-y", "-framerate", str(fps), "-i", str(directory / "frame_%06d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)],
                   check=True, capture_output=True, text=True)
    if not target.is_file() or target.stat().st_size == 0: raise RuntimeError("FFmpeg did not create a valid MP4")
    return str(target)
