"""Local-asset 2D renderer. No hosted AI generation or credit dependency."""
from __future__ import annotations
import json, math, os, shutil, subprocess, tempfile, time
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from collections import OrderedDict
from PIL import Image
from .lipsync import audio_file_to_mouth_timeline, phonemes_to_rig_state_timeline
from .rhubarb_lipsync import rhubarb_audio_to_rig_state_timeline, RhubarbLipSyncError
from .procedural_audio import generate_procedural_bgm
from .performance import PerformanceError, sample_performance_pose
from .rig_ik import RigIKError, solve_rig_ik_chain, validate_ik_chains
from .gait import GaitError, sample_gait
from .sprite_animation import SpriteAnimationError, sequence_frame_path, sprite_sheet_frame_box

ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350)}


_FFMPEG_PRESETS = {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"}


def _ffmpeg_subprocess_env() -> dict[str, str]:
    """Keep FFmpeg's child environment small enough for execve on hosted runners.

    Project payloads and CI metadata can be large; FFmpeg only needs runtime
    loader, executable lookup, temp, and locale variables from the parent.
    """
    allowed = {
        "PATH", "HOME", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL",
        "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "SYSTEMROOT", "WINDIR", "PATHEXT",
    }
    return {key: value for key, value in os.environ.items() if key in allowed}


def _ffmpeg_encoding_options() -> list[str]:
    """Use a speed-oriented, configurable H.264 profile for owned 2D exports."""
    requested = os.getenv("UNTRACED_2D_FFMPEG_PRESET", "veryfast").strip().lower()
    preset = requested if requested in _FFMPEG_PRESETS else "veryfast"
    try:
        crf = int(os.getenv("UNTRACED_2D_FFMPEG_CRF", "23"))
    except (TypeError, ValueError):
        crf = 23
    crf = max(16, min(28, crf))
    return ["-preset", preset, "-crf", str(crf), "-tune", "animation", "-threads", "0"]

class EngineError(ValueError):
    """Invalid project data or missing local assets."""


def _asset_cache_limit() -> int:
    """Return the bounded number of decoded image variants retained per cache."""
    try:
        requested = int(os.getenv("UNTRACED_2D_ASSET_CACHE_ITEMS", "6"))
    except (TypeError, ValueError):
        requested = 6
    return max(1, min(16, requested))


class _ImageLRUCache(OrderedDict):
    """Small LRU for immutable decoded/resized source images shared by scenes."""

    def __init__(self, max_items: int):
        super().__init__()
        self.max_items = max(1, int(max_items))

    def __getitem__(self, key):
        value = super().__getitem__(key)
        self.move_to_end(key)
        return value

    def __setitem__(self, key, value):
        if key in self:
            self.move_to_end(key)
        super().__setitem__(key, value)
        while len(self) > self.max_items:
            self.popitem(last=False)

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
            amount = 0 if t1 == t0 else (seconds - t0) / (t1 - t0)
            easing = sprite.get("easing", "smoothstep")
            if easing == "smoothstep": amount = amount * amount * (3 - 2 * amount)
            elif easing != "linear": raise EngineError("easing must be smoothstep or linear")
            result = dict(base)
            for key in base:
                if key in left or key in right:
                    a, b = float(left.get(key, base[key])), float(right.get(key, base[key]))
                    result[key] = a + (b - a) * amount
            return result
    return {**base, **values(ordered[-1])}

def _normalize_camera(camera: Any) -> dict[str, Any]:
    """Normalize structured camera settings and tolerate authoring text.

    Scene authoring may store a natural-language camera direction (for example,
    "slow push-in") rather than a numeric camera object. Treat that description
    as advisory metadata and use the safe neutral transform instead of crashing
    the entire render. Structured camera objects retain their full behavior.
    """
    if camera is None:
        return {}
    if isinstance(camera, str):
        return {"description": camera.strip()} if camera.strip() else {}
    if not isinstance(camera, dict):
        raise EngineError("camera must be an object or descriptive string")
    normalized = dict(camera)
    normalized_keys = []
    for keyframe in camera.get("keyframes") or []:
        item = dict(keyframe)
        if "zoom" not in item and "scale" in item:
            item["zoom"] = item["scale"]
        normalized_keys.append(item)
    normalized["keyframes"] = normalized_keys
    return normalized


def _camera_state(camera: dict[str, Any], seconds: float) -> dict[str, float]:
    """Sample a cinematic camera timeline with smoothstep easing."""
    camera = _normalize_camera(camera)
    if not isinstance(camera, dict):
        raise EngineError("camera must be an object")
    base = {
        "x": _num(camera.get("x", 0), "camera x"),
        "y": _num(camera.get("y", 0), "camera y"),
        "zoom": _num(camera.get("zoom", 1), "camera zoom", 0.5),
    }
    if base["zoom"] > 4:
        raise EngineError("camera zoom cannot exceed 4")
    keys = camera.get("keyframes") or []
    if not keys:
        return base
    ordered = sorted(keys, key=lambda item: _num(item.get("time"), "camera keyframe time", 0))
    if seconds <= float(ordered[0]["time"]):
        return {**base, **{k: _num(v, f"camera {k}") for k, v in ordered[0].items() if k in base}}
    for left, right in zip(ordered, ordered[1:]):
        t0, t1 = float(left["time"]), float(right["time"])
        if t0 <= seconds <= t1:
            amount = 0 if t1 == t0 else (seconds - t0) / (t1 - t0)
            amount = amount * amount * (3 - 2 * amount)
            state = dict(base)
            for key in base:
                if key in left or key in right:
                    a = _num(left.get(key, base[key]), f"camera {key}")
                    b = _num(right.get(key, base[key]), f"camera {key}")
                    state[key] = a + (b - a) * amount
            if not 0.5 <= state["zoom"] <= 4:
                raise EngineError("camera zoom must remain between 1 and 4")
            return state
    return {**base, **{k: _num(v, f"camera {k}") for k, v in ordered[-1].items() if k in base}}


def _parallax_layer_offset(camera_state: dict[str, float], depth: float) -> tuple[float, float]:
    """Return the pre-composite offset for a depth plane.

    Depth is normalized: 0 is a distant plane (no camera-pan displacement),
    1 is a near plane (full camera-pan displacement). The final camera pass
    translates the whole composite, so this compensating offset makes each
    plane move by camera_pan * depth without changing the authored scene layout.
    """
    plane_depth = _num(depth, "background layer depth")
    if not 0.0 <= plane_depth <= 1.0:
        raise EngineError("background layer depth must be between 0 and 1")
    zoom = _num(camera_state.get("zoom", 1), "camera zoom", 0.5)
    if zoom > 4:
        raise EngineError("camera zoom cannot exceed 4")
    # The production camera stage scales the composite, then translates it
    # in screen pixels. Counteract the non-depth share before that final pass.
    compensation = (1.0 - plane_depth) / zoom
    return (
        -_num(camera_state.get("x", 0), "camera x") * compensation,
        -_num(camera_state.get("y", 0), "camera y") * compensation,
    )


def _apply_scene_color_grade(frame: Image.Image, scene: dict[str, Any]) -> Image.Image:
    """Apply a restrained scene illuminant while preserving the character's base palette."""
    design = scene.get("color_design") or {}
    ambient = design.get("ambient_rgb")
    if not isinstance(ambient, (list, tuple)) or len(ambient) != 3:
        return frame
    channels = frame.convert("RGBA").split()
    graded = []
    for channel, factor in zip(channels[:3], ambient):
        multiplier = max(0.55, min(1.15, float(factor)))
        graded.append(channel.point(lambda value, m=multiplier: max(0, min(255, round(value * m)))))
    graded.append(channels[3])
    return Image.merge("RGBA", tuple(graded))


def _apply_camera(frame: Image.Image, camera: dict[str, Any], seconds: float) -> Image.Image:
    """Apply the virtual camera after scene compositing so all depth layers move together."""
    state = _camera_state(camera, seconds)
    width, height = frame.size
    zoom = state["zoom"]
    if zoom == 1 and state["x"] == 0 and state["y"] == 0:
        return frame
    resized = frame.resize((max(width, round(width * zoom)), max(height, round(height * zoom))),
                           Image.Resampling.LANCZOS)
    max_left, max_top = resized.width - width, resized.height - height
    left = round((max_left / 2) + state["x"] * zoom)
    top = round((max_top / 2) + state["y"] * zoom)
    left = max(0, min(max_left, left))
    top = max(0, min(max_top, top))
    return resized.crop((left, top, left + width, top + height))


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


def _draw_layer(canvas: Image.Image, root: Path, asset_name: str, center_x: float, center_y: float,
                scale: float, rotation: float, opacity: float,
                pivot: list[float] | tuple[float, float] | None = None,
                asset_cache: dict[tuple[str, float], Image.Image] | None = None,
                crop_box: tuple[int, int, int, int] | None = None) -> None:
    cache = asset_cache if asset_cache is not None else {}
    cache_key = (asset_name, scale, crop_box)
    if cache_key not in cache:
        asset = _inside(root, asset_name, "sprite asset")
        source = Image.open(asset).convert("RGBA")
        if crop_box is not None:
            if len(crop_box) != 4 or crop_box[0] < 0 or crop_box[1] < 0 or crop_box[2] > source.width or crop_box[3] > source.height or crop_box[2] <= crop_box[0] or crop_box[3] <= crop_box[1]:
                raise EngineError("sprite sheet crop box is outside the source image")
            source = source.crop(crop_box)
        size = (max(1, round(source.width * scale)), max(1, round(source.height * scale)))
        cache[cache_key] = source.resize(size, Image.Resampling.LANCZOS)
    layer = cache[cache_key].copy()
    # When a pivot is supplied, center_x/center_y represent the world position
    # of that joint (shoulder, hip, neck), not the image center. Keep the joint
    # stationary while the cropped part rotates around it.
    offset_x = offset_y = 0.0
    if pivot is not None:
        if not isinstance(pivot, (list, tuple)) or len(pivot) != 2:
            raise EngineError("rig pivot must be a two-number [x, y] pair")
        px = _num(pivot[0], "pivot x") * scale
        py = _num(pivot[1], "pivot y") * scale
        if not (0 <= px <= layer.width and 0 <= py <= layer.height):
            raise EngineError("rig pivot must be inside its layer")
        dx, dy = px - layer.width / 2, py - layer.height / 2
        radians = math.radians(rotation)
        # Match PIL's rotate(-rotation) convention in screen coordinates.
        offset_x = math.cos(radians) * dx - math.sin(radians) * dy
        offset_y = math.sin(radians) * dx + math.cos(radians) * dy
    if rotation: layer = layer.rotate(-rotation, resample=Image.Resampling.BICUBIC, expand=True)
    if opacity < 1:
        layer.putalpha(layer.getchannel("A").point(lambda p: round(p * opacity)))
    # Clip before compositing so rig parts can safely move beyond the frame.
    left, top = round(center_x - offset_x - layer.width / 2), round(center_y - offset_y - layer.height / 2)
    right, bottom = left + layer.width, top + layer.height
    dst_left, dst_top = max(0, left), max(0, top)
    dst_right, dst_bottom = min(canvas.width, right), min(canvas.height, bottom)
    if dst_left >= dst_right or dst_top >= dst_bottom: return
    crop = layer.crop((dst_left-left, dst_top-top, dst_right-left, dst_bottom-top))
    canvas.alpha_composite(crop, (dst_left, dst_top))


def _apply_spring_lag(
    state: dict[str, float], part: dict[str, Any], seconds: float,
) -> dict[str, float]:
    """Apply deterministic delayed-follow overlap to a part's authored keyframes.

    Sampling a delayed target makes renders frame-order independent: seeking to a
    timestamp produces the same pose as rendering the whole sequence.
    """
    settings = part.get("spring_lag")
    if settings is None:
        return state
    if not isinstance(settings, dict):
        raise EngineError("rig spring_lag must be an object")
    delay = _num(settings.get("delay_seconds", 0.08), "spring lag delay", 0)
    if delay > 0.5:
        raise EngineError("spring lag delay cannot exceed 0.5 seconds")
    max_translation = _num(settings.get("max_translation_px", 3), "spring lag translation", 0)
    max_rotation = _num(settings.get("max_rotation_degrees", 1.5), "spring lag rotation", 0)
    if max_translation > 12 or max_rotation > 8:
        raise EngineError("spring lag exceeds safe motion bounds")
    if delay == 0:
        return state
    target = _motion(part, max(0.0, seconds - delay))
    result = dict(state)
    for key, limit in (("x", max_translation), ("y", max_translation),
                       ("rotation", max_rotation)):
        lag = target[key] - state[key]
        result[key] += max(-limit, min(limit, lag))
    return result


def _apply_rig_idle_motion(
    state: dict[str, float], part: dict[str, Any], seconds: float,
) -> dict[str, float]:
    """Apply bounded, deterministic secondary motion to authored rig parts."""
    idle = part.get("idle_motion")
    if idle is None:
        return state
    if not isinstance(idle, dict):
        raise EngineError("rig idle_motion must be an object")
    frequency = _num(idle.get("frequency_hz", 0.25), "idle frequency", 0.01)
    phase = _num(idle.get("phase_radians", 0), "idle phase")
    wave = math.sin(2 * math.pi * frequency * seconds + phase)
    result = dict(state)
    limits = {
        "x_amplitude": ("x", 8.0),
        "y_amplitude": ("y", 8.0),
        "rotation_amplitude": ("rotation", 3.0),
        "scale_amplitude": ("scale", 0.03),
    }
    for config_key, (state_key, maximum) in limits.items():
        amplitude = _num(idle.get(config_key, 0), f"idle {config_key}")
        if abs(amplitude) > maximum:
            raise EngineError(f"idle {config_key} cannot exceed {maximum}")
        if state_key == "scale":
            result[state_key] *= 1.0 + amplitude * wave
            if result[state_key] <= 0:
                raise EngineError("idle scale must remain positive")
        else:
            result[state_key] += amplitude * wave
    return result


def _apply_character_rim_lighting(
    layer: Image.Image, settings: dict[str, Any] | list[dict[str, Any]] | None,
) -> Image.Image:
    """Add restrained directional edge light to a transparent character-only layer."""
    if settings is None:
        return layer
    sources = settings if isinstance(settings, list) else [settings]
    if not all(isinstance(source, dict) for source in sources):
        raise EngineError("rim_lights must be an object or a list of objects")
    from PIL import ImageChops, ImageFilter
    result = layer.copy()
    for source in sources:
        color = source.get("color", [160, 195, 235])
        if not isinstance(color, (list, tuple)) or len(color) != 3:
            raise EngineError("rim light color must be an RGB triplet")
        rgb = tuple(int(_num(channel, "rim light color", 0)) for channel in color)
        if any(channel > 255 for channel in rgb):
            raise EngineError("rim light color channels cannot exceed 255")
        intensity = _num(source.get("intensity", 0.2), "rim light intensity", 0)
        if intensity > 1:
            raise EngineError("rim light intensity cannot exceed 1")
        edge_width = int(_num(source.get("edge_width", 3), "rim light edge width", 1))
        if edge_width > 9:
            raise EngineError("rim light edge width cannot exceed 9")
        direction = str(source.get("direction", "left")).lower()
        offsets = {"left": (edge_width, 0), "right": (-edge_width, 0),
                   "top": (0, edge_width), "bottom": (0, -edge_width)}
        if direction not in offsets:
            raise EngineError("rim light direction must be left, right, top or bottom")
        dx, dy = offsets[direction]
        alpha = result.getchannel("A")
        edge = ImageChops.subtract(alpha, ImageChops.offset(alpha, dx, dy))
        edge = ImageChops.multiply(edge, alpha)
        if edge_width > 1:
            kernel = edge_width if edge_width % 2 else edge_width + 1
            edge = edge.filter(ImageFilter.MaxFilter(kernel))
            edge = ImageChops.multiply(edge, alpha)
        softness = _num(source.get("softness", 1.0), "rim light softness", 0)
        if softness > 8:
            raise EngineError("rim light softness cannot exceed 8")
        if softness:
            edge = edge.filter(ImageFilter.GaussianBlur(softness))
            edge = ImageChops.multiply(edge, alpha)
        edge = edge.point(lambda value, strength=intensity: round(value * strength))
        tint = Image.new("RGBA", result.size, (*rgb, 255))
        tint.putalpha(edge)
        result.alpha_composite(tint)
    return result



def _apply_character_light_sources(
    layer: Image.Image, lighting: dict[str, Any] | list[dict[str, Any]] | None,
) -> Image.Image:
    """Apply soft, position-based light falloff to character pixels only."""
    if lighting is None:
        return layer
    sources = lighting.get("sources", []) if isinstance(lighting, dict) else lighting
    if not isinstance(sources, list):
        raise EngineError("character_lights must be a list or an object with sources")
    from PIL import ImageChops, ImageDraw, ImageFilter
    result = layer.copy()
    width, height = result.size
    light_size = (max(1, width // 4), max(1, height // 4))
    character_alpha = result.getchannel("A")
    for source in sources:
        if not isinstance(source, dict):
            raise EngineError("each character light must be an object")
        position = source.get("position", [0.5, 0.5])
        color = source.get("color", [220, 230, 255])
        if not isinstance(position, (list, tuple)) or len(position) != 2:
            raise EngineError("character light position must be [x, y]")
        if not isinstance(color, (list, tuple)) or len(color) != 3:
            raise EngineError("character light color must be an RGB triplet")
        px = _num(position[0], "character light x", 0)
        py = _num(position[1], "character light y", 0)
        if px > 1 or py > 1:
            raise EngineError("character light position must be normalized between 0 and 1")
        rgb = tuple(int(_num(channel, "character light color", 0)) for channel in color)
        if any(channel > 255 for channel in rgb):
            raise EngineError("character light color channels cannot exceed 255")
        radius = _num(source.get("radius", 0.3), "character light radius", 0.01)
        intensity = _num(source.get("intensity", 0.25), "character light intensity", 0)
        if radius > 1 or intensity > 1:
            raise EngineError("character light radius and intensity cannot exceed 1")
        cx, cy = round(px * light_size[0]), round(py * light_size[1])
        rx, ry = max(1, round(radius * light_size[0])), max(1, round(radius * light_size[1]))
        falloff = Image.new("L", light_size, 0)
        ImageDraw.Draw(falloff).ellipse(
            (cx-rx, cy-ry, cx+rx, cy+ry), fill=round(190 * intensity)
        )
        falloff = falloff.filter(ImageFilter.GaussianBlur(max(1, round(min(rx, ry) * 0.42))))
        falloff = falloff.resize(result.size, Image.Resampling.BICUBIC)
        falloff = ImageChops.multiply(falloff, character_alpha)
        tint = Image.new("RGBA", result.size, (*rgb, 255))
        tint.putalpha(falloff)
        result.alpha_composite(tint)
    return result


def _apply_scene_light_sources(
    canvas: Image.Image, lighting: dict[str, Any] | None,
) -> Image.Image:
    """Add soft practical/moon light pools to the background plate."""
    if not lighting:
        return canvas
    if not isinstance(lighting, dict):
        raise EngineError("lighting must be an object")
    sources = lighting.get("sources") or []
    if not isinstance(sources, list):
        raise EngineError("lighting sources must be a list")
    from PIL import ImageDraw, ImageFilter
    result = canvas.copy()
    width, height = result.size
    # Build each soft light pool at quarter resolution, then upscale once. This
    # keeps dynamic-camera renders from blurring a full 1080x1920 overlay per frame.
    light_size = (max(1, width // 4), max(1, height // 4))
    for source in sources:
        if not isinstance(source, dict):
            raise EngineError("each lighting source must be an object")
        color = source.get("color", [255, 210, 160])
        position = source.get("position", [0.5, 0.5])
        if not isinstance(color, (list, tuple)) or len(color) != 3:
            raise EngineError("light source color must be an RGB triplet")
        if not isinstance(position, (list, tuple)) or len(position) != 2:
            raise EngineError("light source position must be [x, y] in normalized 0..1 coordinates")
        rgb = tuple(int(_num(channel, "light source color", 0)) for channel in color)
        if any(channel > 255 for channel in rgb):
            raise EngineError("light source color channels cannot exceed 255")
        px = _num(position[0], "light source x", 0)
        py = _num(position[1], "light source y", 0)
        if px > 1 or py > 1:
            raise EngineError("light source position must be normalized between 0 and 1")
        radius = _num(source.get("radius", 0.25), "light source radius", 0.01)
        if radius > 1:
            raise EngineError("light source radius cannot exceed 1")
        intensity = _num(source.get("intensity", 0.2), "light source intensity", 0)
        if intensity > 1:
            raise EngineError("light source intensity cannot exceed 1")
        cx, cy = round(px * light_size[0]), round(py * light_size[1])
        rx, ry = max(1, round(radius * light_size[0])), max(1, round(radius * light_size[1]))
        glow = Image.new("RGBA", light_size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(glow)
        draw.ellipse((cx-rx, cy-ry, cx+rx, cy+ry), fill=(*rgb, round(110 * intensity)))
        glow = glow.filter(ImageFilter.GaussianBlur(max(1, round(min(rx, ry) * 0.42))))
        glow = glow.resize(result.size, Image.Resampling.BICUBIC)
        result.alpha_composite(glow)
    return result


def _resolve_rig_transforms(
    rig: list[dict[str, Any]], motions: dict[str, Any], seconds: float,
    root_state: dict[str, float],
    performance_offsets: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, float]]:
    """Resolve parent-child transforms with optional rigid-head locks and bounded idle motion."""
    parts = {str(part["id"]): part for part in rig}
    local = {}
    for part_id, part in parts.items():
        animated = dict(part)
        animated.update(motions.get(part_id, {}))
        state = _motion(animated, seconds)
        idle_part = part
        if (
            "idle_motion" not in part
            and str(part_id).lower() in {"torso", "body", "chest"}
            and part.get("auto_breathe", True) is not False
        ):
            # A subtle CPU-only breathing loop makes static torso rigs feel alive.
            # Explicit idle_motion (including None) or auto_breathe=False wins.
            idle_part = {**part, "idle_motion": {"frequency_hz": 0.22, "y_amplitude": 2.5}}
        state = _apply_rig_idle_motion(state, idle_part, seconds)
        state = _apply_spring_lag(state, animated, seconds)
        # Performance offsets are local joint motion, so child limbs inherit
        # parent rotation and translation through the existing hierarchy.
        offset = (performance_offsets or {}).get(part_id, {})
        for key in ("x", "y", "rotation"):
            if key in offset:
                state[key] += _num(offset[key], f"performance {part_id}.{key}")
        constraints = part.get("constraints") or {}
        if not isinstance(constraints, dict):
            raise EngineError(f"rig constraints for {part_id} must be an object")
        if constraints.get("rigid_head"):
            # Keep the raster head silhouette rigid; it may inherit character scale,
            # but not breathing scale from the torso parent.
            state["scale"] = _num(part.get("scale", 1), "head scale", 0.01)
        local[part_id] = state
    resolved: dict[str, dict[str, float]] = {}
    visiting: set[str] = set()
    def resolve(part_id: str) -> dict[str, float]:
        if part_id in resolved: return resolved[part_id]
        if part_id in visiting: raise EngineError(f"rig parent cycle includes part: {part_id}")
        visiting.add(part_id)
        part, state = parts[part_id], local[part_id]
        parent_id = part.get("parent")
        if parent_id is None: parent = root_state
        else:
            parent_id = str(parent_id)
            if parent_id not in parts: raise EngineError(f"rig part {part_id} has unknown parent: {parent_id}")
            parent = resolve(parent_id)
        constraints = part.get("constraints") or {}
        if constraints.get("rigid_head"):
            max_translation = _num(constraints.get("max_translation_px", 4), "head max translation", 0)
            max_rotation = _num(constraints.get("max_rotation_degrees", 6), "head max rotation", 0)
            parent_scale = max(parent["scale"], 1e-9)
            base_x = _num(part.get("x", 0), "head base x")
            base_y = _num(part.get("y", 0), "head base y")
            state_x = base_x + max(
                -max_translation / parent_scale,
                min(max_translation / parent_scale, state["x"] - base_x),
            )
            state_y = base_y + max(
                -max_translation / parent_scale,
                min(max_translation / parent_scale, state["y"] - base_y),
            )
            world_rotation = root_state["rotation"] + max(
                -max_rotation,
                min(max_rotation, parent["rotation"] + state["rotation"] - root_state["rotation"]),
            )
        else:
            state_x, state_y = state["x"], state["y"]
            world_rotation = parent["rotation"] + state["rotation"]
        radians = math.radians(parent["rotation"])
        local_x, local_y = state_x * parent["scale"], state_y * parent["scale"]
        world = {
            "x": parent["x"] + math.cos(radians) * local_x - math.sin(radians) * local_y,
            "y": parent["y"] + math.sin(radians) * local_x + math.cos(radians) * local_y,
            "scale": (
                root_state["scale"] * state["scale"]
                if constraints.get("rigid_head")
                else parent["scale"] * state["scale"]
            ),
            "rotation": world_rotation,
            "opacity": parent["opacity"] * state["opacity"],
        }
        visiting.remove(part_id); resolved[part_id] = world
        return world
    for part_id in parts: resolve(part_id)
    return resolved


def _apply_rig_ik(
    rig: list[dict[str, Any]], motions: dict[str, Any], seconds: float,
    root_state: dict[str, float], chains: Any,
) -> dict[str, Any]:
    """Solve declared 2D limb chains and express joint positions in parent-local rig space."""
    if chains is None:
        return motions
    try:
        validated = validate_ik_chains(rig, chains)
    except RigIKError as exc:
        raise EngineError(str(exc)) from exc
    if not validated:
        return motions
    solved_motions = {key: dict(value) for key, value in motions.items()}
    base_transforms = _resolve_rig_transforms(rig, solved_motions, seconds, root_state)

    def parent_local(point: tuple[float, float], parent: dict[str, float]) -> tuple[float, float]:
        scale = parent["scale"]
        if not math.isfinite(scale) or scale <= 0:
            raise EngineError("IK parent scale must be finite and positive")
        dx, dy = point[0] - parent["x"], point[1] - parent["y"]
        angle = math.radians(parent["rotation"])
        return ((math.cos(angle) * dx + math.sin(angle) * dy) / scale,
                (-math.sin(angle) * dx + math.cos(angle) * dy) / scale)

    for chain in validated:
        root_id, upper_id, lower_id = (str(chain[k]) for k in ("root_part", "upper_part", "lower_part"))
        root = base_transforms[root_id]
        target_spec = chain["target"]
        target_motion = {
            "x": float(target_spec["x"]), "y": float(target_spec["y"]),
            "keyframes": target_spec.get("keyframes") or [],
            "easing": target_spec.get("easing", "smoothstep"),
        }
        target_state = _motion(target_motion, seconds)
        target_x, target_y = target_state["x"], target_state["y"]
        if target_spec.get("space", "world") == "root_local":
            angle = math.radians(root["rotation"])
            target_x, target_y = (
                root["x"] + root["scale"] * (math.cos(angle) * target_x - math.sin(angle) * target_y),
                root["y"] + root["scale"] * (math.sin(angle) * target_x + math.cos(angle) * target_y),
            )
        upper_length = _num(chain["upper_length"], "IK upper_length", 0.000001) * root["scale"]
        lower_length = _num(chain["lower_length"], "IK lower_length", 0.000001) * root["scale"]
        try:
            result, mapped = solve_rig_ik_chain(
                (root["x"], root["y"]), (target_x, target_y),
                upper_length, lower_length, root["rotation"],
                float(chain.get("upper_bind_angle", 0)),
                float(chain.get("lower_bind_angle", 0)),
                int(chain.get("bend_direction", 1)),
            )
        except (RigIKError, ValueError, TypeError) as exc:
            raise EngineError(f"IK chain {chain['id']}: {exc}") from exc

        upper_local_xy = parent_local((result.joint.x, result.joint.y), root)
        upper_motion = solved_motions.setdefault(upper_id, {})
        upper_motion.update({"x": upper_local_xy[0], "y": upper_local_xy[1],
                             "rotation": mapped["upper_rotation"]})
        upper_transform = dict(base_transforms[upper_id])
        upper_transform.update({"x": result.joint.x, "y": result.joint.y,
                                "rotation": mapped["upper_world_rotation"]})
        lower_local_xy = parent_local((result.target.x, result.target.y), upper_transform)
        lower_motion = solved_motions.setdefault(lower_id, {})
        lower_motion.update({"x": lower_local_xy[0], "y": lower_local_xy[1],
                             "rotation": mapped["lower_rotation"]})
    return solved_motions




def _apply_gait_to_rig(
    sprite: dict[str, Any],
    seconds: float,
    root_state: dict[str, float],
    motions: dict[str, Any],
    chains: Any,
) -> tuple[dict[str, float], dict[str, Any], Any]:
    """Apply opt-in gait targets to an authored rig without changing legacy scenes.

    Gait is deliberately explicit: callers provide world ground height, root
    speed, and the two foot IK chain IDs. The authored rig must contain those
    chains. No anatomy or foot locations are inferred from artwork.
    """
    spec = sprite.get("gait")
    if spec is None:
        return root_state, motions, chains
    if not isinstance(spec, dict):
        raise EngineError("gait must be an object")
    required = ("speed", "ground_y", "left_foot_chain", "right_foot_chain")
    missing = [key for key in required if key not in spec]
    if missing:
        raise EngineError(f"gait is missing required fields: {', '.join(missing)}")
    if not isinstance(chains, list):
        raise EngineError("gait requires character ik_chains")
    chain_ids = {str(item.get("id")) for item in chains if isinstance(item, dict)}
    left_id, right_id = str(spec["left_foot_chain"]), str(spec["right_foot_chain"])
    if left_id == right_id or left_id not in chain_ids or right_id not in chain_ids:
        raise EngineError("gait foot chain IDs must reference two distinct character ik_chains")
    try:
        pose = sample_gait(
            seconds,
            root_x=root_state["x"],
            ground_y=spec["ground_y"],
            speed=spec["speed"],
            period=spec.get("period", 1.0),
            stride_length=spec.get("stride_length", 48.0),
            foot_lift=spec.get("foot_lift", 18.0),
            stance_fraction=spec.get("stance_fraction", 0.6),
            pelvis_bob=spec.get("pelvis_bob", 4.0),
            arm_swing=spec.get("arm_swing", 18.0),
        )
    except GaitError as exc:
        raise EngineError(f"invalid gait configuration: {exc}") from exc

    updated_root = dict(root_state)
    updated_root["y"] += float(pose["pelvis_y_offset"])
    updated_motions = {key: dict(value) for key, value in motions.items()}
    for field, pose_key in (("left_arm_part", "left_arm_rotation"),
                            ("right_arm_part", "right_arm_rotation")):
        part_id = spec.get(field)
        if part_id is None:
            continue
        part_id = str(part_id)
        part_motion = updated_motions.setdefault(part_id, {})
        if part_motion.get("keyframes") and any("rotation" in frame for frame in part_motion["keyframes"]):
            raise EngineError(f"gait arm part {part_id} cannot also animate rotation keyframes")
        part_motion["rotation"] = _num(part_motion.get("rotation", 0), f"{part_id} rotation") + float(pose[pose_key])

    updated_chains = [dict(chain) for chain in chains]
    for chain in updated_chains:
        chain_id = str(chain.get("id", ""))
        if chain_id == left_id:
            foot = pose["left_leg"]
        elif chain_id == right_id:
            foot = pose["right_leg"]
        else:
            continue
        chain["target"] = {"space": "world", "x": foot["foot_x"], "y": foot["foot_y"]}
    return updated_root, updated_motions, updated_chains



def _apply_ground_shadow(canvas: Image.Image, sprite: dict[str, Any], root_state: dict[str, float]) -> Image.Image:
    """Composite a soft oval shadow beneath a rigged character's foot anchor."""
    spec = sprite.get("ground_shadow")
    if spec is None:
        return canvas
    if not isinstance(spec, dict):
        raise EngineError("ground_shadow must be an object")
    from PIL import ImageDraw, ImageFilter
    width = _num(spec.get("width", 170), "ground shadow width", 1)
    height = _num(spec.get("height", 26), "ground shadow height", 1)
    offset_y = _num(spec.get("offset_y", 78), "ground shadow offset")
    opacity = _num(spec.get("opacity", 0.24), "ground shadow opacity", 0)
    blur = _num(spec.get("blur", 10), "ground shadow blur", 0)
    if width > canvas.width * 0.8 or height > canvas.height * 0.2 or opacity > 1 or blur > 40:
        raise EngineError("ground shadow exceeds safe rendering bounds")
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    cx = _num(root_state.get("x", 0), "ground shadow x")
    cy = _num(root_state.get("y", 0), "ground shadow y") + offset_y
    draw.ellipse((round(cx-width/2), round(cy-height/2), round(cx+width/2), round(cy+height/2)),
                 fill=(8, 9, 12, round(150 * opacity)))
    if blur:
        overlay = overlay.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(overlay)
    return canvas


def _draw(canvas: Image.Image, root: Path, sprite: dict[str, Any], seconds: float,
          characters: dict[str, Any] | None = None,
          asset_cache: dict[tuple[str, float], Image.Image] | None = None) -> None:
    character_id = sprite.get("character_id")
    character = (characters or {}).get(character_id, {}) if character_id else {}
    root_state = _motion(sprite, seconds)

    # A character's rig is defined once in the project character registry.
    # Scenes animate named parts only; they cannot silently swap the identity assets.
    rig = character.get("rig") if character_id else None
    if rig is not None:
        canvas = _apply_ground_shadow(canvas, sprite, root_state)
        if not isinstance(rig, list) or not rig:
            raise EngineError(f"character {character_id} rig must be a non-empty list")
        motions = sprite.get("part_motion") or {}
        if not isinstance(motions, dict):
            raise EngineError("part_motion must be an object keyed by rig part id")
        root_state, motions, ik_chains = _apply_gait_to_rig(
            sprite, seconds, root_state, motions, character.get("ik_chains")
        )
        seen: set[str] = set()
        for part in rig:
            part_id = str(part.get("id", ""))
            if not part_id or part_id in seen:
                raise EngineError(f"character {character_id} rig part ids must be unique and non-empty")
            seen.add(part_id)
            if not part.get("asset"):
                raise EngineError(f"rig part {part_id} is missing its asset")
        unknown = set(motions) - seen
        if unknown:
            raise EngineError(f"unknown rig part motion ids: {', '.join(sorted(unknown))}")
        performance = sprite.get("performance")
        performance_offsets = None
        if performance is not None:
            try:
                performance_offsets = sample_performance_pose(performance, rig, seconds)
            except PerformanceError as exc:
                raise EngineError(str(exc)) from exc
        motions = _apply_rig_ik(rig, motions, seconds, root_state, ik_chains)
        transforms = _resolve_rig_transforms(
            rig, motions, seconds, root_state, performance_offsets
        )
        character_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        for part in rig:
            constraints = part.get("constraints") or {}
            if constraints.get("helper_anchor"):
                # Invisible joint anchors provide true shoulder/hip roots for limb IK.
                # They inherit parent transforms but are not composited as artwork.
                continue
            part_id = str(part["id"]); state = transforms[part_id]
            transition = _active_part_transition(part, sprite, part_id, seconds)
            if transition is None:
                part_asset = _active_part_asset(part, sprite, part_id, seconds)
                _draw_layer(character_layer, root, part_asset, state["x"], state["y"],
                            state["scale"], state["rotation"], state["opacity"],
                            part.get("pivot"), asset_cache)
            else:
                from_asset, to_asset, blend = transition
                from_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
                to_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
                for target, asset in ((from_layer, from_asset), (to_layer, to_asset)):
                    _draw_layer(target, root, asset, state["x"], state["y"],
                                state["scale"], state["rotation"], state["opacity"],
                                part.get("pivot"), asset_cache)
                character_layer.alpha_composite(Image.blend(from_layer, to_layer, blend))
        character_layer = _apply_character_light_sources(
            character_layer, sprite.get("character_lights")
        )
        character_layer = _apply_character_rim_lighting(
            character_layer, sprite.get("rim_lights") or sprite.get("rim_light")
        )
        canvas.alpha_composite(character_layer)
        return

    character_assets = character.get("expressions", {}) if character_id else {}
    asset_name = _character_asset(sprite, characters or {})
    states = sprite.get("states") or []
    if not isinstance(states, list): raise EngineError("sprite states must be a list")
    if states:
        ordered = sorted(states, key=lambda item: _num(item.get("time"), "state time", 0))
        active = ordered[0]
        for candidate in ordered:
            if _num(candidate.get("time"), "state time", 0) <= seconds: active = candidate
            else: break
        asset_name = str(active.get("asset", character_assets.get(str(active.get("expression")), asset_name) if character_id else asset_name))
    # Named pack clips (idle/walk/run/talk/jump) resolve through the character
    # registry. A scene may override the selected clip; explicit state tracks
    # remain higher priority for expression changes.
    clip_name = sprite.get("clip")
    clip_spec = None
    if clip_name is not None:
        clips = character.get("animation_clips", {}) if character_id else {}
        if not isinstance(clips, dict) or clip_name not in clips:
            raise EngineError(f"character {character_id} has no animation clip: {clip_name}")
        clip_spec = clips[clip_name]
        if not isinstance(clip_spec, dict):
            raise EngineError(f"character animation clip {clip_name} must be an object")
    # A transparent PNG sequence is a real animated sprite source, not a still-frame
    # slideshow. Explicit expression/state changes take precedence at their timestamps.
    animation = sprite.get("animation") or (clip_spec if clip_spec and "frames" in clip_spec else None)
    if animation is not None and not states:
        try:
            asset_name = sequence_frame_path(animation, seconds)
        except SpriteAnimationError as exc:
            raise EngineError(str(exc)) from exc
    crop_box = None
    sprite_sheet = sprite.get("sprite_sheet") or (clip_spec.get("sprite_sheet") if clip_spec else None)
    if sprite_sheet is not None and not states and animation is None:
        try:
            sheet_name = str(sprite_sheet.get("asset", ""))
            if not sheet_name:
                raise SpriteAnimationError("sprite_sheet requires an asset path")
            sheet_path = _inside(root, sheet_name, "sprite sheet")
            with Image.open(sheet_path) as sheet_image:
                crop_box = sprite_sheet_frame_box(sprite_sheet, seconds, sheet_image.size)
            asset_name = sheet_name
        except SpriteAnimationError as exc:
            raise EngineError(str(exc)) from exc
    character_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    _draw_layer(character_layer, root, asset_name, root_state["x"], root_state["y"],
                root_state["scale"], root_state["rotation"], root_state["opacity"],
                asset_cache=asset_cache, crop_box=crop_box)
    character_layer = _apply_character_light_sources(
        character_layer, sprite.get("character_lights")
    )
    character_layer = _apply_character_rim_lighting(
        character_layer, sprite.get("rim_lights") or sprite.get("rim_light")
    )
    canvas.alpha_composite(character_layer)


def _scene_background(scene: dict[str, Any], root: Path, size: tuple[int, int], seconds: float,
                      frame_index: int, asset_cache: dict[tuple[str, int, int, float], Image.Image] | None = None) -> Image.Image:
    """Compose still-image background layers with subtle independent parallax and atmosphere."""
    width, height = size
    base_name = scene.get("background")
    if base_name:
        # Scene backgrounds are immutable during a render. Re-opening and
        # resizing a 1080x1920 plate for every frame caused thousands of
        # redundant disk reads in long 60 FPS renders. Reuse the prepared
        # cover image, but return a copy because later composition mutates it.
        cache = asset_cache if asset_cache is not None else {}
        cache_key = (f"__base_background__:{base_name}", width, height, 1.0)
        if cache_key not in cache:
            background_path = _inside(root, str(base_name), "background")
            with Image.open(background_path) as source_image:
                cache[cache_key] = _cover(source_image.convert("RGBA"), size)
        canvas = cache[cache_key].copy()
    else:
        canvas = Image.new("RGBA", size, (5, 8, 18, 255))
    layers = scene.get("background_layers") or []
    if not isinstance(layers, list):
        raise EngineError("background_layers must be a list")
    camera = _normalize_camera(scene.get("camera"))
    camera_state = _camera_state(camera, seconds)
    drift = _num(camera.get("parallax_pixels", 0), "camera parallax_pixels", 0)
    for layer_spec in layers:
        if not isinstance(layer_spec, dict) or not layer_spec.get("asset"):
            raise EngineError("each background layer requires an asset")
        asset_name = str(layer_spec["asset"])
        state = _motion(layer_spec, seconds)
        scale = state["scale"]
        if scale <= 0: raise EngineError("background layer scale must be positive")
        cache = asset_cache if asset_cache is not None else {}
        cache_key = (asset_name, width, height, scale)
        if cache_key not in cache:
            source = Image.open(_inside(root, asset_name, "background layer")).convert("RGBA")
            cache[cache_key] = source.resize((max(1, round(source.width * scale * width / 1080)),
                                               max(1, round(source.height * scale * height / 1920))),
                                              Image.Resampling.LANCZOS)
        layer = cache[cache_key].copy()
        depth = _num(layer_spec.get("depth", 0.5), "background layer depth")
        parallax_x, parallax_y = _parallax_layer_offset(camera_state, depth)
        offset_x = state["x"] + parallax_x + math.sin(seconds * 0.7) * drift * depth
        offset_y = state["y"] + parallax_y + math.sin(seconds * 0.43) * drift * depth * 0.35
        if state["opacity"] < 1:
            layer.putalpha(layer.getchannel("A").point(lambda p: round(p * state["opacity"])))
        x, y = round((width-layer.width)/2 + offset_x), round((height-layer.height)/2 + offset_y)
        canvas.alpha_composite(layer, (x, y))
    effects = scene.get("effects") or {}
    if not isinstance(effects, dict): raise EngineError("effects must be an object")
    rain = effects.get("rain")
    if rain:
        from PIL import ImageDraw
        import random
        if not isinstance(rain, dict): raise EngineError("rain effect must be an object")
        count = int(_num(rain.get("count", 100), "rain count", 0))
        if count > 2000: raise EngineError("rain count cannot exceed 2000")
        speed = _num(rain.get("speed", 360), "rain speed", 0)
        opacity = int(min(255, _num(rain.get("opacity", 75), "rain opacity", 0)))
        length = _num(rain.get("length", 22), "rain length", 1)
        wind_angle = max(-60.0, min(60.0, _num(rain.get("wind_angle_degrees", 0), "rain wind angle")))
        seed = int(rain.get("seed", 17))
        rng = random.Random(seed)
        overlay = Image.new("RGBA", size, (0, 0, 0, 0)); draw = ImageDraw.Draw(overlay)
        for _ in range(count):
            x0 = rng.randrange(width); y0 = rng.randrange(height)
            y = int((y0 + seconds * speed) % (height + length))
            x = int((x0 + math.tan(math.radians(wind_angle)) * (y-y0)) % width)
            draw.line((x, y, x-5, y+length), fill=(174, 207, 232, opacity), width=1)
        canvas.alpha_composite(overlay)
    snow = effects.get("snow")
    if snow:
        from PIL import ImageDraw
        import random
        if not isinstance(snow, dict): raise EngineError("snow effect must be an object")
        count = int(_num(snow.get("count", 80), "snow count", 0))
        if count > 1500: raise EngineError("snow count cannot exceed 1500")
        speed = _num(snow.get("speed", 55), "snow speed", 0)
        drift = _num(snow.get("drift", 0.2), "snow drift", 0)
        if drift > 1: raise EngineError("snow drift cannot exceed 1")
        rng = random.Random(int(snow.get("seed", 37)))
        overlay = Image.new("RGBA", size, (0, 0, 0, 0)); draw = ImageDraw.Draw(overlay)
        for _ in range(count):
            x0 = rng.randrange(width); y0 = rng.randrange(height)
            y = int((y0 + seconds * speed) % height)
            x = int((x0 + math.sin(seconds * 0.7 + y0) * drift * 85) % width)
            radius = rng.choice((1, 1, 2, 3))
            draw.ellipse((x-radius, y-radius, x+radius, y+radius),
                         fill=(232, 241, 248, 175))
        canvas.alpha_composite(overlay)
    lightning = effects.get("lightning")
    if lightning:
        if not isinstance(lightning, dict): raise EngineError("lightning effect must be an object")
        if lightning.get("enabled", True):
            import math as _math
            cycle = seconds % _num(lightning.get("period", 5.2), "lightning period", 0.5)
            pulse = max(0.0, 1.0 - abs(cycle - 0.10) / 0.07)
            pulse += max(0.0, 1.0 - abs(cycle - 0.28) / 0.055) * 0.55
            alpha = int(min(95, 72 * pulse))
            if alpha:
                flash = Image.new("RGBA", size, (205, 222, 239, alpha))
                canvas.alpha_composite(flash)
    spray = effects.get("tire_spray")
    if spray:
        from PIL import ImageDraw
        import random
        if not isinstance(spray, dict): raise EngineError("tire_spray effect must be an object")
        intensity = _num(spray.get("intensity", 0), "tire spray intensity", 0)
        if intensity > 1: raise EngineError("tire spray intensity cannot exceed 1")
        count = int(_num(spray.get("count", 36), "tire spray count", 0))
        if count > 300: raise EngineError("tire spray count cannot exceed 300")
        wheels = spray.get("wheels", [{"x_ratio":0.35,"y_ratio":0.80},{"x_ratio":0.64,"y_ratio":0.80}])
        if not isinstance(wheels, list) or len(wheels) > 4: raise EngineError("tire spray wheels must be a list of at most four positions")
        rng = random.Random(int(spray.get("seed", 29)))
        overlay = Image.new("RGBA", size, (0, 0, 0, 0)); draw = ImageDraw.Draw(overlay)
        for wheel in wheels:
            if not isinstance(wheel, dict): raise EngineError("each tire spray wheel must be an object")
            wx = _num(wheel.get("x_ratio"), "tire spray wheel x_ratio") * width
            wy = _num(wheel.get("y_ratio"), "tire spray wheel y_ratio") * height
            for particle in range(count):
                phase = (seconds * (1.7 + intensity * 2.8) + rng.random() * 2.4) % 2.4
                spread = rng.uniform(-1.0, 1.0)
                travel = phase * (24 + 76 * intensity)
                x = wx - travel - phase * 18
                y = wy + spread * (8 + phase * 32) - phase * 8
                alpha = int(18 + 70 * intensity * max(0.0, 1.0 - phase / 2.4))
                radius = max(1, int(1 + intensity * 2))
                draw.ellipse((x-radius, y-radius, x+radius, y+radius),
                             fill=(175, 207, 222, alpha))
                if particle % 3 == 0:
                    draw.line((x, y, x-5-int(7*intensity), y-2),
                              fill=(190, 218, 230, max(8, alpha-8)), width=1)
        canvas.alpha_composite(overlay)
    glow = effects.get("glow")
    if glow:
        from PIL import ImageDraw, ImageFilter
        if not isinstance(glow, list): raise EngineError("glow effect must be a list")
        overlay = Image.new("RGBA", size, (0, 0, 0, 0)); draw = ImageDraw.Draw(overlay)
        for light in glow:
            x = (_num(light["x_ratio"], "glow x_ratio") * width
                 if "x_ratio" in light else _num(light.get("x"), "glow x"))
            y = (_num(light["y_ratio"], "glow y_ratio") * height
                 if "y_ratio" in light else _num(light.get("y"), "glow y"))
            radius = _num(light.get("radius", 80), "glow radius", 1)
            period = _num(light.get("period", 3), "glow period", 0.01)
            strength = _num(light.get("opacity", 55), "glow opacity", 0)
            pulse = 0.78 + 0.22 * math.sin(2 * math.pi * seconds / period)
            color = tuple(light.get("color", [255, 177, 105]))
            if len(color) != 3 or any(not 0 <= int(v) <= 255 for v in color):
                raise EngineError("glow color must be an RGB triplet")
            alpha = int(min(255, strength * pulse))
            draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(*map(int, color), alpha))
        canvas.alpha_composite(overlay.filter(ImageFilter.GaussianBlur(24)))
    return _apply_scene_light_sources(canvas, scene.get("lighting"))


def _draw_title_hook_overlay(
    frame: Image.Image, project: dict[str, Any], scene: dict[str, Any],
    scene_index: int, seconds: float,
) -> Image.Image:
    """Burn a restrained episode hook into the opening five seconds."""
    title = str(scene.get("title_card") or project.get("story_title") or project.get("title") or "").strip()
    if not title or (scene_index != 0 and not scene.get("title_card")) or seconds < 0 or seconds > 5.0:
        return frame
_CAPTION_LANGUAGE_FONTS = {
    "hi": ("devanagari", "NotoSansDevanagari"),
    "hindi": ("devanagari", "NotoSansDevanagari"),
    "mr": ("devanagari", "NotoSansDevanagari"),
    "marathi": ("devanagari", "NotoSansDevanagari"),
    "en": ("latin", "NotoSans"),
    "english": ("latin", "NotoSans"),
    "bn": ("bengali", "NotoSansBengali"),
    "bengali": ("bengali", "NotoSansBengali"),
    "gu": ("gujarati", "NotoSansGujarati"),
    "gujarati": ("gujarati", "NotoSansGujarati"),
    "pa": ("gurmukhi", "NotoSansGurmukhi"),
    "punjabi": ("gurmukhi", "NotoSansGurmukhi"),
    "ta": ("tamil", "NotoSansTamil"),
    "tamil": ("tamil", "NotoSansTamil"),
    "te": ("telugu", "NotoSansTelugu"),
    "telugu": ("telugu", "NotoSansTelugu"),
    "kn": ("kannada", "NotoSansKannada"),
    "kannada": ("kannada", "NotoSansKannada"),
    "ml": ("malayalam", "NotoSansMalayalam"),
    "malayalam": ("malayalam", "NotoSansMalayalam"),
    "or": ("oriya", "NotoSansOriya"),
    "odia": ("oriya", "NotoSansOriya"),
    "ur": ("arabic", "NotoNaskhArabic"),
    "arabic": ("arabic", "NotoNaskhArabic"),
}


def _caption_language_key(language: str | None, text: str = "") -> str:
    raw_language = str(language or "").strip()
    value = raw_language.lower().replace("_", "-")
    aliases = {"hi-in": "hi", "mr-in": "mr", "en-in": "en", "en-us": "en",
               "en-gb": "en", "bn-in": "bn", "gu-in": "gu", "pa-in": "pa",
               "ta-in": "ta", "te-in": "te", "kn-in": "kn", "ml-in": "ml"}
    value = aliases.get(value, value)
    if value in _CAPTION_LANGUAGE_FONTS:
        return value
    if raw_language:
        raise EngineError(f"no subtitle font mapping for selected language: {raw_language}")
    # Older projects without a language field retain a script-based fallback.
    if any(0x0900 <= ord(char) <= 0x097F for char in text):
        return "hi"
    if any(ord(char) > 127 and char.isalpha() for char in text):
        raise EngineError("subtitle language is missing for non-Latin text")
    return "en"


def _caption_font_family(language: str | None, text: str = "") -> str:
    key = _caption_language_key(language, text)
    return _CAPTION_LANGUAGE_FONTS[key][1]


def _load_caption_font(text: str, size: int, project_root: Path | None = None,
                       configured_font: str | None = None, require_font: bool = False,
                       language: str | None = None):
    """Load a shaping-capable font selected from the project's chosen language."""
    from PIL import ImageFont

    key = _caption_language_key(language, text)
    script, family = _CAPTION_LANGUAGE_FONTS[key]
    candidates: list[str] = []
    if configured_font:
        font_path = Path(str(configured_font)).expanduser()
        if not font_path.is_absolute() and project_root is not None:
            font_path = (Path(project_root) / font_path).resolve()
            if Path(project_root).resolve() not in font_path.parents:
                raise EngineError("subtitle font must stay inside the project folder")
        if not font_path.is_file():
            if require_font:
                raise EngineError(f"required subtitle font not found: {font_path}")
        else:
            candidates.append(str(font_path))
    elif project_root is not None:
        bundled_font = Path(project_root) / "assets" / "fonts" / f"{family}-Bold.ttf"
        if bundled_font.is_file():
            candidates.append(str(bundled_font))

    candidates.extend([
        f"/usr/share/fonts/truetype/noto/{family}-Bold.ttf",
        f"/usr/share/fonts/truetype/noto/{family}-Regular.ttf",
    ])
    if script == "latin":
        candidates.append("DejaVuSans.ttf")

    for candidate in dict.fromkeys(candidates):
        try:
            return ImageFont.truetype(candidate, size, layout_engine=ImageFont.Layout.RAQM)
        except (OSError, AttributeError, ValueError):
            continue
    raise EngineError(
        f"{family} subtitle font unavailable for selected language '{language or key}'. "
        "Install the matching Noto font package; refusing to render missing-glyph boxes."
    )


def _draw_title_hook_overlay(
    frame: Image.Image, project: dict[str, Any], scene: dict[str, Any],
    scene_index: int, seconds: float,
) -> Image.Image:
    """Burn a restrained episode hook into the opening five seconds."""
    title = str(scene.get("title_card") or project.get("story_title") or project.get("topic") or project.get("title") or "").strip()
    if title.casefold() in {"untraced episode", "untraced story", "episode"}:
        title = str(project.get("story_title") or project.get("topic") or "").strip()
    if not title or (scene_index != 0 and not scene.get("title_card")) or seconds < 0 or seconds > 5.0:
        return frame
    from PIL import ImageDraw
    result = frame.copy().convert("RGBA")
    width, height = result.size
    fade_in = min(1.0, seconds / 0.55)
    fade_out = min(1.0, max(0.0, (5.0 - seconds) / 0.65))
    alpha = round(226 * min(fade_in, fade_out))
    if alpha <= 0:
        return frame
    draw = ImageDraw.Draw(result, "RGBA")
    margin = round(width * 0.075)
    top = round(height * (0.115 if height > width else 0.075))
    box = (margin, top, width - margin, top + round(height * 0.105))
    draw.rounded_rectangle(box, radius=max(12, round(width * 0.018)), fill=(12, 13, 18, alpha), outline=(218, 170, 82, min(220, alpha)), width=max(2, width // 540))
    font = _load_caption_font(title, max(22, round(width * 0.038)), language=project.get("language") or project.get("language_code"))
    draw.text((margin + 22, top + round(height * 0.018)), title[:90], font=font, fill=(255, 226, 166, alpha))
    return result.convert(frame.mode)


def _draw_dialogue_subtitle(frame: Image.Image, scene: dict[str, Any], project_root: Path | None = None,
                            seconds: float = 0.0, language: str | None = None,
                            enabled: bool = True) -> Image.Image:
    """Render captions only after the project explicitly passes subtitle quality review.

    The renderer call site controls the project-level quality gate. This helper remains
    enabled by default for direct unit tests and explicit internal use; a scene-level
    subtitle flag can still disable captions.
    """
    if not enabled:
        return frame
    dialogue_value = scene.get("dialogue") or scene.get("narration") or ""
    if scene.get("subtitle") is False or not str(dialogue_value).strip():
        return frame
    from PIL import ImageDraw
    result = frame.copy()
    draw = ImageDraw.Draw(result, "RGBA")
    width, height = result.size
    speaker = str(scene.get("speaker", "")).strip()
    dialogue = str(dialogue_value).strip()
    margin = max(28, round(width * 0.07))
    box_width = width - margin * 2
    font_size = max(18, round(width * 0.027))
    speaker_size = max(16, round(font_size * 0.72))
    style = scene.get("subtitle_style") or {}
    if not isinstance(style, dict):
        raise EngineError("subtitle_style must be an object")
    configured_font = style.get("font_path")
    font_text = speaker + " " + dialogue
    body_font = _load_caption_font(font_text, font_size, project_root, configured_font,
                                   bool(style.get("require_font", False)), language)
    speaker_font = _load_caption_font(speaker or dialogue, speaker_size, project_root, configured_font,
                                      bool(style.get("require_font", False)), language)

    words = dialogue.split()
    chunks = [words[index:index + 3] for index in range(0, len(words), 3)]
    if not chunks:
        return frame
    try:
        duration = max(0.0, float(scene.get("duration", 0)))
    except (TypeError, ValueError):
        duration = 0.0
    if duration > 0 and len(chunks) > 1:
        chunk_index = min(len(chunks) - 1, int(max(0.0, seconds) / duration * len(chunks)))
    else:
        chunk_index = 0
    caption = " ".join(chunks[chunk_index])

    lines: list[str] = []
    current = ""
    for word in caption.split():
        candidate = f"{current} {word}".strip()
        if current and draw.textbbox((0, 0), candidate, font=body_font)[2] > box_width - 44:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    line_height = font_size + 9
    speaker_height = speaker_size + 12 if speaker else 0
    box_height = 28 + speaker_height + line_height * len(lines) + 20
    top = height - max(34, round(height * 0.045)) - box_height
    draw.rounded_rectangle((margin, top, width - margin, top + box_height),
                           radius=max(12, round(width * 0.018)), fill=(0, 0, 0, 190))
    y = top + 14
    if speaker:
        draw.text((margin + 22, y), speaker, font=speaker_font, fill=(255, 209, 102, 255))
        y += speaker_height
    for line in lines:
        draw.text((margin + 22, y), line, font=body_font, fill=(255, 255, 255, 255))
        y += line_height
    return result


def _apply_reference_grade(frame: Image.Image, grade: dict[str, Any] | None) -> Image.Image:
    """Apply a restrained, deterministic cinematic grade from a saved reference profile."""
    if not grade:
        return frame
    from PIL import ImageEnhance
    image = frame.convert("RGB")
    for key, enhancer in (("brightness", ImageEnhance.Brightness),
                          ("contrast", ImageEnhance.Contrast),
                          ("saturation", ImageEnhance.Color)):
        value = _num(grade.get(key, 1.0), f"reference grade {key}", 0.0)
        if value > 2.0:
            raise EngineError(f"reference grade {key} cannot exceed 2")
        image = enhancer(image).enhance(value)
    tint = grade.get("tint")
    if tint is not None:
        if not isinstance(tint, list) or len(tint) != 3 or any(
            not isinstance(v, int) or v < 0 or v > 255 for v in tint
        ):
            raise EngineError("reference grade tint must be an RGB triplet")
        opacity = _num(grade.get("tint_opacity", 0), "reference grade tint_opacity", 0)
        if opacity > 0.35:
            raise EngineError("reference grade tint_opacity cannot exceed 0.35")
        overlay = Image.new("RGB", image.size, tuple(tint))
        image = Image.blend(image, overlay, opacity)
    return image.convert("RGBA")



def _apply_untraced_watermark(frame: Image.Image, project_root: Path | None = None) -> Image.Image:
    """Apply one fixed, subtle top-right UNTRACED brand watermark to every rendered frame.

    A transparent PNG can be supplied by the deployment through UNTRACED_LOGO_PATH.
    If that asset is not mounted, retain a typographic brand mark rather than silently
    producing an unbranded video. The logo file is never synthesized or modified.
    """
    from PIL import ImageDraw, ImageFont
    result = frame.convert("RGBA")
    width, height = result.size
    logo_setting = os.getenv("UNTRACED_LOGO_PATH", "").strip()
    logo_path = Path(logo_setting).expanduser() if logo_setting else None
    if logo_path and not logo_path.is_absolute() and project_root is not None:
        logo_path = (project_root / logo_path).resolve()
        if project_root.resolve() not in logo_path.parents:
            raise EngineError("UNTRACED logo path must stay inside the project folder")
    margin = max(18, round(width * 0.035))
    max_width = max(90, round(width * 0.19))
    if logo_path and logo_path.is_file():
        with Image.open(logo_path) as source:
            logo = source.convert("RGBA")
        if logo.width > max_width:
            scaled_h = max(1, round(logo.height * max_width / logo.width))
            logo = logo.resize((max_width, scaled_h), Image.Resampling.LANCZOS)
        alpha = logo.getchannel("A").point(lambda value: round(value * 0.62))
        logo.putalpha(alpha)
        result.alpha_composite(logo, (width - margin - logo.width, margin))
    else:
        draw = ImageDraw.Draw(result, "RGBA")
        label = "UNTRACED"
        font_size = max(15, round(width * 0.022))
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", font_size)
        except OSError:
            font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), label, font=font)
        x = width - margin - (bbox[2] - bbox[0])
        y = margin
        pad_x, pad_y = max(7, width // 180), max(4, width // 360)
        draw.rounded_rectangle((x-pad_x, y-pad_y, width-margin+pad_x, y+(bbox[3]-bbox[1])+pad_y),
                               radius=max(5, width//180), fill=(5, 8, 18, 105),
                               outline=(218, 170, 82, 125), width=max(1, width//900))
        draw.text((x, y-bbox[1]), label, font=font, fill=(255, 255, 255, 165),
                  stroke_width=0)
    return result

def _apply_reference_profile(project: dict[str, Any], profile_name: str | None) -> dict[str, Any]:
    """Apply saved style defaults without changing script, dialogue, assets or character IDs."""
    if profile_name is None:
        return project
    if not isinstance(profile_name, str) or not profile_name.strip():
        raise EngineError("reference_profile must be a non-empty profile name")
    profile_path = Path(__file__).with_name("reference_profiles.json")
    try:
        catalog = json.loads(profile_path.read_text(encoding="utf-8"))
        profile = catalog["profiles"][profile_name]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise EngineError(f"unknown or unreadable reference profile: {profile_name}") from exc
    import copy
    configured = copy.deepcopy(project)
    configured["reference_profile"] = profile_name
    configured["_reference_grade"] = profile.get("render_grade", {})
    defaults = profile.get("render_defaults", {})
    for scene in configured.get("scenes", []):
        if defaults.get("camera") and not scene.get("camera"):
            scene["camera"] = copy.deepcopy(defaults["camera"])
        if defaults.get("effects"):
            effects = scene.setdefault("effects", {})
            for key, value in defaults["effects"].items():
                effects.setdefault(key, copy.deepcopy(value))
        # Scene authors may opt into explicit per-profile framing without
        # changing the authored layout used by any other profile or render.
        layouts = scene.get("reference_profile_layouts") or {}
        profile_layout = layouts.get(profile_name, {})
        if not isinstance(profile_layout, dict):
            raise EngineError("reference_profile_layouts entries must be objects")
        sprite_layouts = profile_layout.get("sprites", profile_layout)
        if not isinstance(sprite_layouts, dict):
            raise EngineError("reference profile sprite layouts must be objects")
        for sprite in scene.get("sprites", []):
            sprite_id = str(sprite.get("id", ""))
            overrides = sprite_layouts.get(sprite_id)
            if overrides is not None:
                if not isinstance(overrides, dict):
                    raise EngineError(f"reference layout for sprite {sprite_id} must be an object")
                sprite.update(copy.deepcopy(overrides))
    return configured


def _scene_timeline_offsets(scene_frame_counts: list[int], overlaps: list[int], fps: int) -> list[float]:
    """Return each scene's start time on the final, crossfaded output timeline."""
    if fps <= 0:
        raise EngineError("fps must be positive")
    if len(overlaps) != max(0, len(scene_frame_counts) - 1):
        raise EngineError("one overlap is required between each pair of scenes")
    offsets: list[float] = []
    output_start_frame = 0
    for index, frame_count in enumerate(scene_frame_counts):
        if frame_count < 0:
            raise EngineError("scene frame counts cannot be negative")
        offsets.append(output_start_frame / fps)
        output_start_frame += frame_count
        if index < len(overlaps):
            overlap = overlaps[index]
            if overlap < 0 or overlap > min(frame_count, scene_frame_counts[index + 1]):
                raise EngineError("scene overlap is outside the adjacent scene frame range")
            output_start_frame -= overlap
    return offsets


def _scene_transition_overlaps(
    scenes: list[dict[str, Any]], scene_frames: list[list[Path]],
    transition_type: str, transition_seconds: float, fps: int,
) -> list[int]:
    """Calculate overlaps from each incoming scene's authored transition."""
    if len(scenes) != len(scene_frames):
        raise EngineError("one scene frame list is required per scene")
    overlaps: list[int] = []
    for index in range(len(scene_frames) - 1):
        incoming_spec = scenes[index + 1].get("transition_in")
        if isinstance(incoming_spec, dict):
            incoming_type = incoming_spec.get("type", transition_type)
            incoming_seconds = _num(
                incoming_spec.get("duration", transition_seconds),
                "scene transition duration", 0,
            )
        else:
            incoming_type = incoming_spec or transition_type
            incoming_seconds = transition_seconds
        if incoming_type == "match_action":
            incoming_type = "crossfade"
        if incoming_type not in ("cut", "crossfade"):
            raise EngineError("scene transition_in must be cut, crossfade or match_action")
        if incoming_type == "cut" or incoming_seconds <= 0:
            overlaps.append(0)
            continue
        requested = round(incoming_seconds * fps)
        limit = min(len(scene_frames[index]), len(scene_frames[index + 1]))
        overlaps.append(max(0, min(requested, limit)))
    return overlaps



def _prepare_scene_timing(
    scenes: list[dict[str, Any]],
    transition_type: str,
    transition_seconds: float,
    fps: int,
    mouth_timeline: list[dict[str, Any]] | None = None,
    part_id: str | None = None,
    character_id: str | None = None,
) -> tuple[list[int], list[int]]:
    """Resolve output timing and attach lip-sync before any scene frames are rendered."""
    if fps <= 0:
        raise EngineError("fps must be positive")
    frame_counts: list[int] = []
    elapsed = 0.0
    for scene in scenes:
        duration = _num(scene.get("duration"), "scene duration", 0.001)
        start_frame = round(elapsed * fps)
        elapsed += duration
        end_frame = round(elapsed * fps)
        frame_counts.append(max(1, end_frame - start_frame))
    # Only frame counts are needed to resolve crossfade overlaps; no images exist yet.
    overlaps = _scene_transition_overlaps(
        scenes, [[None] * count for count in frame_counts],
        transition_type, transition_seconds, fps,
    )
    if mouth_timeline is not None:
        if not part_id:
            raise EngineError("audio_lipsync requires local asset and part_id")
        offsets = _scene_timeline_offsets(frame_counts, overlaps, fps)
        _apply_lipsync_to_scenes(
            scenes, mouth_timeline, part_id, offsets, character_id=character_id,
        )
    return frame_counts, overlaps


def _timeline_from_offset(timeline: list[dict[str, Any]], offset_seconds: float) -> list[dict[str, Any]]:
    """Slice a global state timeline into scene-local time, carrying its active state in."""
    offset = _num(offset_seconds, "timeline offset", 0)
    ordered = sorted(timeline, key=lambda item: _num(item.get("time"), "part state time", 0))
    local: list[dict[str, Any]] = []
    active = None
    for item in ordered:
        item_time = _num(item.get("time"), "part state time", 0)
        if item_time <= offset:
            active = item
        else:
            local.append({"time": item_time - offset, "state": str(item.get("state", ""))})
    if active is not None:
        local.insert(0, {"time": 0.0, "state": str(active.get("state", ""))})
    return local


def _part_state_timeline(
    part: dict[str, Any], sprite: dict[str, Any], part_id: str, seconds: float,
) -> list[dict[str, Any]]:
    """Return authored state keys or a deterministic automatic eye-blink track.

    Authored state keys always win. For eye rigs with open/closed drawings and
    no authored eye track, create a subtle blink every 3.6 seconds. The schedule
    is derived only from the timestamp, so seeking and parallel frame rendering
    produce identical results.
    """
    timeline = (
        (sprite.get("part_states") or {}).get(part_id)
        or (sprite.get("part_motion") or {}).get(part_id, {}).get("states")
        or []
    )
    if timeline:
        return timeline
    states = part.get("states") or {}
    if not {"open", "closed"}.issubset(states):
        return []
    default_eye = str(part_id).lower() in {"eye", "eyes", "eyelids", "left_eye", "right_eye"}
    setting = part.get("auto_blink", default_eye)
    if setting is False or setting is None:
        return []
    if setting is True:
        setting = {}
    if not isinstance(setting, dict):
        raise EngineError(f"rig part {part_id} auto_blink must be a boolean or object")
    interval = _num(setting.get("interval_seconds", 3.6), "auto blink interval", 1.0)
    duration = _num(setting.get("duration_seconds", 0.15), "auto blink duration", 0.03)
    if interval > 10 or duration > 0.5 or duration >= interval:
        raise EngineError("auto blink interval/duration is outside safe bounds")
    cycle = max(1, int(seconds // interval))
    timeline = [{"time": 0.0, "state": "open"}]
    for index in range(max(1, cycle - 1), cycle + 2):
        blink_at = index * interval
        timeline.append({"time": blink_at, "state": "closed"})
        timeline.append({"time": blink_at + duration, "state": "open"})
    return timeline


def _active_part_transition(
    part: dict[str, Any], sprite: dict[str, Any], part_id: str, seconds: float,
) -> tuple[str, str, float] | None:
    """Return a smooth cross-fade between adjacent authored expression drawings.

    The transition is centered on each state boundary. This creates in-between
    visual frames for blinks and mouth poses instead of a one-frame hard swap.
    """
    states = part.get("states") or {}
    timeline = _part_state_timeline(part, sprite, part_id, seconds)
    if not states or len(timeline) < 2:
        return None
    duration = _num(part.get("transition_seconds", sprite.get("state_transition_seconds", 0.10)),
                    "state transition seconds", 0)
    if duration > 0.5:
        raise EngineError("state transition seconds cannot exceed 0.5")
    if duration == 0:
        return None
    ordered = sorted(timeline, key=lambda value: _num(value.get("time"), "part state time", 0))
    for previous, current in zip(ordered, ordered[1:]):
        boundary = _num(current.get("time"), "part state time", 0)
        start, end = boundary - duration / 2, boundary + duration / 2
        if start <= seconds <= end:
            from_name, to_name = str(previous.get("state", "")), str(current.get("state", ""))
            if from_name not in states or to_name not in states:
                raise EngineError(f"rig part {part_id} has an unknown transition state")
            amount = max(0.0, min(1.0, (seconds - start) / duration))
            amount = amount * amount * (3.0 - 2.0 * amount)
            return str(states[from_name]), str(states[to_name]), amount
    return None


def _active_part_asset(part: dict[str, Any], sprite: dict[str, Any], part_id: str, seconds: float) -> str:
    """Resolve timed mouth/eye/face states without changing the locked character identity."""
    asset = str(part["asset"])
    states = part.get("states") or {}
    timeline = _part_state_timeline(part, sprite, part_id, seconds)
    if not states or not timeline: return asset
    active = None
    for item in sorted(timeline, key=lambda value: _num(value.get("time"), "part state time", 0)):
        if _num(item.get("time"), "part state time", 0) <= seconds: active = item
        else: break
    if active is None: return asset
    state_name = str(active.get("state", ""))
    if state_name not in states:
        raise EngineError(f"rig part {part_id} has no state: {state_name}")
    return str(states[state_name])

def _resolve_aspect(project: dict[str, Any], requested: str | None) -> str:
    """Use an explicit render override, otherwise honor the aspect authored in the project."""
    aspect = requested if requested is not None else project.get("aspect_ratio", "9:16")
    if not isinstance(aspect, str) or aspect not in ASPECTS:
        raise EngineError("aspect must be 9:16, 16:9 or 4:5")
    return str(aspect)


def _apply_lipsync_to_scenes(
    scenes: list[dict[str, Any]],
    mouth_timeline: list[dict[str, Any]],
    part_id: str,
    scene_offsets: list[float],
    character_id: str | None = None,
) -> None:
    """Attach a narration timeline only to the requested character, or all legacy targets."""
    if len(scenes) != len(scene_offsets):
        raise EngineError("one lip-sync offset is required for each scene")
    if character_id is not None and (not isinstance(character_id, str) or not character_id.strip()):
        raise EngineError("audio_lipsync character_id must be a non-empty string")
    for scene, scene_offset in zip(scenes, scene_offsets):
        for sprite in scene.get("sprites") or []:
            if character_id is not None and sprite.get("character_id") != character_id:
                continue
            part_states = sprite.setdefault("part_states", {})
            part_states[part_id] = _timeline_from_offset(mouth_timeline, scene_offset)


def _apply_camera_transform(frame: Image.Image, camera: dict[str, Any], seconds: float) -> Image.Image:
    """Apply authored pan/zoom to the complete composited frame, not just the background."""
    if not camera:
        return frame
    state = _camera_state(_normalize_camera(camera), seconds)
    zoom = state["zoom"]
    if not 0.5 <= zoom <= 3:
        raise EngineError("camera zoom must be between 0.5 and 3")
    width, height = frame.size
    scaled = frame.resize((max(1, round(width * zoom)), max(1, round(height * zoom))), Image.Resampling.LANCZOS)
    # A smaller-than-frame image is centered on a blurred copy to avoid hard empty borders.
    if zoom < 1:
        from PIL import ImageFilter
        backdrop = frame.filter(ImageFilter.GaussianBlur(max(8, round(24 * (1 - zoom)))))
        backdrop = backdrop.resize((width, height), Image.Resampling.LANCZOS)
        x = round((width - scaled.width) / 2 + state["x"])
        y = round((height - scaled.height) / 2 + state["y"])
        backdrop.alpha_composite(scaled, (x, y))
        return backdrop
    x = round((width - scaled.width) / 2 + state["x"])
    y = round((height - scaled.height) / 2 + state["y"])
    output = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    # Crop the zoomed composite to the viewport. Translation is applied in screen pixels.
    output.alpha_composite(scaled.crop((max(0, -x), max(0, -y),
        min(scaled.width, width - x), min(scaled.height, height - y))),
        (max(0, x), max(0, y)))
    return output


def render_project(project_file: str | Path, output_dir: str | Path, aspect: str | None = None, fps: int | None = None, reference_profile: str | None = None, progress_callback=None) -> dict[str, Any]:
    source = Path(project_file).resolve(); root = source.parent
    if source.suffix.lower() in {".blend", ".sif", ".sifz"}:
        from .external_animation_adapters import render_external_animation
        settings_path = source.with_suffix(source.suffix + ".adapter.json")
        settings = {}
        if settings_path.is_file():
            try:
                settings = json.loads(settings_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise EngineError(f"invalid external adapter settings: {exc}") from exc
        rate = int(fps or settings.get("fps", 24))
        result = render_external_animation(
            source, output_dir,
            adapter_id=settings.get("adapter_id"),
            fps=rate,
            start_frame=int(settings.get("start_frame", 1)),
            end_frame=int(settings.get("end_frame", rate)),
            timeout_seconds=int(settings.get("timeout_seconds", 900)),
        )
        if result.get("status") != "rendered":
            raise EngineError(
                f"External animation adapter {result.get('status')}: "
                f"{result.get('reason') or 'no valid frame sequence'}"
            )
        return {
            "frames": len(result["frames"]), "fps": rate,
            "duration": round(len(result["frames"]) / rate, 3),
            "scene_duration_total": round(len(result["frames"]) / rate, 3),
            "transition": {"type": "cut", "duration_seconds": 0},
            "width": None, "height": None, "aspect": aspect or "external",
            "output_dir": str(Path(output_dir).resolve()),
            "external_adapter": result["adapter"],
        }
    if not source.is_file(): raise EngineError(f"project JSON not found: {source}")
    try: project = json.loads(source.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc: raise EngineError(f"invalid project JSON: {exc}") from exc
    selected_profile = reference_profile or project.get("reference_profile")
    project = _apply_reference_profile(project, selected_profile)
    reference_grade = project.get("_reference_grade")
    aspect = _resolve_aspect(project, aspect)
    width, height = ASPECTS[aspect]; rate = int(fps or project.get("fps", 24))
    if not 1 <= rate <= 60: raise EngineError("fps must be between 1 and 60")
    characters = project.get("characters") or {}
    if not isinstance(characters, dict): raise EngineError("characters must be an object keyed by character_id")
    audio_lipsync = project.get("audio_lipsync")
    mouth_timeline = None
    if audio_lipsync:
        if not isinstance(audio_lipsync, dict) or not audio_lipsync.get("part_id"):
            raise EngineError("audio_lipsync requires part_id")
        target_character_id = audio_lipsync.get("character_id")
        if target_character_id is not None and (
            not isinstance(target_character_id, str) or not target_character_id.strip()
        ):
            raise EngineError("audio_lipsync character_id must be a non-empty string")
        if target_character_id is not None and target_character_id not in characters:
            raise EngineError(f"unknown audio_lipsync character_id: {target_character_id}")
        phoneme_events = audio_lipsync.get("phoneme_events")
        if phoneme_events is not None:
            source_scenes = project.get("scenes")
            if not isinstance(source_scenes, list) or not source_scenes:
                raise EngineError("phoneme lip-sync requires a non-empty scene list")
            episode_duration = sum(
                _num(scene.get("duration"), "scene duration", 0.001)
                for scene in source_scenes
            )
            try:
                if target_character_id is None:
                    raise EngineError("phoneme lip-sync requires an explicit character_id so dialogue is not applied to every character")
                rig_parts = (characters[target_character_id].get("rig") or [])
                mouth_part_id = str(audio_lipsync["part_id"])
                mouth_part = next(
                    (part for part in rig_parts if isinstance(part, dict) and str(part.get("id")) == mouth_part_id),
                    None,
                )
                mouth_states = mouth_part.get("states") if isinstance(mouth_part, dict) else None
                if not isinstance(mouth_states, dict) or not mouth_states:
                    raise EngineError(f"phoneme lip-sync rig part {mouth_part_id} has no declared mouth states")
                mouth_timeline = phonemes_to_rig_state_timeline(
                    phoneme_events,
                    duration_seconds=episode_duration,
                    available_states=list(mouth_states),
                    phoneme_map=audio_lipsync.get("phoneme_map"),
                    silence_state=audio_lipsync.get("silence_state"),
                )
            except (TypeError, ValueError) as exc:
                raise EngineError(f"invalid phoneme lip-sync timeline: {exc}") from exc
        else:
            if not audio_lipsync.get("asset"):
                raise EngineError("audio_lipsync requires asset or timed phoneme_events")
            audio_path = _inside(root, str(audio_lipsync["asset"]), "lip-sync audio")
            recognizer = str(audio_lipsync.get("recognizer", "amplitude")).strip().lower()
            if recognizer == "rhubarb":
                if target_character_id is None:
                    raise EngineError("Rhubarb lip-sync requires an explicit character_id so dialogue is not applied to every character")
                rig_parts = (characters[target_character_id].get("rig") or [])
                mouth_part_id = str(audio_lipsync["part_id"])
                mouth_part = next(
                    (part for part in rig_parts if isinstance(part, dict) and str(part.get("id")) == mouth_part_id),
                    None,
                )
                mouth_states = mouth_part.get("states") if isinstance(mouth_part, dict) else None
                if not isinstance(mouth_states, dict) or not mouth_states:
                    raise EngineError(f"Rhubarb lip-sync rig part {mouth_part_id} has no declared mouth states")
                try:
                    mouth_timeline = rhubarb_audio_to_rig_state_timeline(
                        audio_path,
                        available_states=list(mouth_states),
                        recognizer=str(audio_lipsync.get("rhubarb_recognizer", "phonetic")),
                        dialog_text=audio_lipsync.get("dialog_text"),
                        shape_map=audio_lipsync.get("rhubarb_map"),
                        silence_state=audio_lipsync.get("silence_state"),
                        timeout_seconds=int(audio_lipsync.get("timeout_seconds", 180)),
                    )
                except (RhubarbLipSyncError, OSError, ValueError) as exc:
                    raise EngineError(f"Rhubarb lip-sync failed: {exc}") from exc
            elif recognizer == "amplitude":
                mouth_timeline = audio_file_to_mouth_timeline(
                    audio_path,
                    fps=rate,
                    threshold=_num(audio_lipsync.get("threshold", 0.018), "lip-sync threshold", 0.000001),
                    medium_state=audio_lipsync.get("medium_state", "half"),
                    open_threshold=_num(
                        audio_lipsync.get("open_threshold", 0.08),
                        "lip-sync open threshold",
                        0.000001,
                    ),
                )
            else:
                raise EngineError("audio_lipsync.recognizer must be 'amplitude' or 'rhubarb'")
    scenes = project.get("scenes")
    if not isinstance(scenes, list) or not scenes: raise EngineError("project must contain at least one scene")
    transition = project.get("transition") or {}
    if not isinstance(transition, dict): raise EngineError("transition must be an object")
    transition_type = transition.get("type", "cut")
    if transition_type not in ("cut", "crossfade"): raise EngineError("transition type must be cut or crossfade")
    transition_seconds = _num(transition.get("duration", 0), "transition duration", 0)
    if transition_type == "cut": transition_seconds = 0
    output = Path(output_dir).resolve(); output.mkdir(parents=True, exist_ok=True)
    scene_frames: list[list[Path] | None] = [None] * len(scenes)
    duration_total = 0.0
    # Resolve transition overlaps and attach narration mouth states BEFORE drawing.
    # Applying them after the frame loop silently produced videos with no lip-sync.
    scene_frame_counts, overlaps = _prepare_scene_timing(
        scenes, transition_type, transition_seconds, rate,
        mouth_timeline=mouth_timeline,
        part_id=str(audio_lipsync["part_id"]) if mouth_timeline is not None else None,
        character_id=audio_lipsync.get("character_id") if mouth_timeline is not None else None,
    )
    total_scene_frames = max(1, sum(scene_frame_counts))
    completed_scene_frames = 0
    last_progress_at = time.monotonic()
    progress_lock = threading.Lock()
    worker_local = threading.local()
    try:
        requested_workers = int(os.getenv("UNTRACED_2D_RENDER_WORKERS", "2"))
    except (TypeError, ValueError):
        requested_workers = 2
    # Conservative CPU bound: two independent scene segments can render at once.
    # Keep caches thread-local so Pillow image objects are never mutated across workers.
    render_workers = max(1, min(2, requested_workers, len(scenes), os.cpu_count() or 1))
    print(f"[render] rendering {len(scenes)} independent scenes with {render_workers} worker(s)", flush=True)

    def render_scene(scene_index: int, temp_root: Path) -> tuple[int, list[Path], float]:
        nonlocal completed_scene_frames, last_progress_at
        scene = scenes[scene_index]
        duration = _num(scene.get("duration"), "scene duration", 0.001)
        scene_frame_count = scene_frame_counts[scene_index]
        if not scene.get("background") and not scene.get("background_layers"):
            raise EngineError("scene requires background or background_layers")
        sprites = scene.get("sprites") or []
        if not isinstance(sprites, list):
            raise EngineError("scene sprites must be a list")
        scene_dir = temp_root / f"scene_{scene_index:04d}"
        scene_dir.mkdir()
        paths: list[Path] = []
        camera = _normalize_camera(scene.get("camera"))
        dynamic_background = bool(
            scene.get("effects")
            or _num(camera.get("parallax_pixels", 0), "camera parallax_pixels", 0)
            or camera.get("keyframes")
        )
        if not hasattr(worker_local, "background_cache"):
            cache_limit = _asset_cache_limit()
            worker_local.background_cache = _ImageLRUCache(cache_limit)
            worker_local.sprite_cache = _ImageLRUCache(cache_limit)
        background_cache = worker_local.background_cache
        sprite_cache = worker_local.sprite_cache
        background = _scene_background(scene, root, (width, height), 0, 0, background_cache)
        print(
            f"[render] scene {scene_index + 1}/{len(scenes)}: "
            f"{scene_frame_count} frames at {rate} fps ({width}x{height})",
            flush=True,
        )
        progress_interval = max(1, rate * 5)
        for local_frame in range(scene_frame_count):
            timestamp = local_frame / rate
            frame = (_scene_background(scene, root, (width, height), timestamp, local_frame, background_cache)
                     if dynamic_background else background.copy())
            for sprite in sprites:
                _draw(frame, root, sprite, timestamp, characters, sprite_cache)
            frame = _apply_scene_color_grade(frame, scene)
            frame = _apply_camera_transform(frame, camera, timestamp)
            frame = _draw_dialogue_subtitle(
                frame, scene, root, timestamp,
                project.get("language") or project.get("language_code"),
                enabled=False,
            )
            frame = _draw_title_hook_overlay(frame, project, scene, scene_index, timestamp)
            frame = _apply_reference_grade(frame, reference_grade)
            frame = _apply_untraced_watermark(frame, root)
            frame_path = scene_dir / f"frame_{local_frame:06d}.png"
            frame.save(frame_path, compress_level=1)
            paths.append(frame_path)
            progress_now = time.monotonic()
            with progress_lock:
                completed_scene_frames += 1
                should_report = (
                    progress_now - last_progress_at >= 30
                    or local_frame + 1 == scene_frame_count
                )
                if should_report:
                    progress = {
                        "scene_index": scene_index + 1,
                        "scene_count": len(scenes),
                        "scene_frame": local_frame + 1,
                        "scene_frames": scene_frame_count,
                        "completed_frames": completed_scene_frames,
                        "total_frames": total_scene_frames,
                        "percent": round(min(100.0, completed_scene_frames * 100.0 / total_scene_frames), 1),
                    }
                    if callable(progress_callback):
                        try:
                            progress_callback(progress)
                        except Exception as exc:
                            print("[render] progress callback unavailable: " + str(exc)[:180], flush=True)
                    last_progress_at = progress_now
            if (
                (local_frame + 1) % progress_interval == 0
                or local_frame + 1 == scene_frame_count
            ):
                print(
                    f"[render] scene {scene_index + 1}/{len(scenes)}: "
                    f"{local_frame + 1}/{scene_frame_count} frames complete",
                    flush=True,
                )
        return scene_index, paths, duration

    with tempfile.TemporaryDirectory(prefix="untraced-2d-scenes-") as temp:
        temp_root = Path(temp)
        # Scene boundaries are independent render segments. Workers render them
        # concurrently; the deterministic ordered join below applies transitions.
        with ThreadPoolExecutor(max_workers=render_workers, thread_name_prefix="untraced-scene") as executor:
            for scene_index, paths, duration in executor.map(
                lambda index: render_scene(index, temp_root), range(len(scenes))
            ):
                scene_frames[scene_index] = paths
                duration_total += duration

        print("[render] assembling final frame sequence", flush=True)
        output_index = 0
        for scene_index, maybe_paths in enumerate(scene_frames):
            paths = maybe_paths or []
            incoming = overlaps[scene_index - 1] if scene_index > 0 else 0
            outgoing = overlaps[scene_index] if scene_index < len(overlaps) else 0
            if scene_index > 0 and incoming:
                previous = scene_frames[scene_index - 1] or []
                for offset in range(incoming):
                    left = Image.open(previous[len(previous) - incoming + offset]).convert("RGBA")
                    right = Image.open(paths[offset]).convert("RGBA")
                    amount = (offset + 1) / (incoming + 1)
                    Image.blend(left, right, amount).save(output / f"frame_{output_index:06d}.png", compress_level=1)
                    output_index += 1
            stop = len(paths) - outgoing
            for path in paths[incoming:stop]:
                shutil.copyfile(path, output / f"frame_{output_index:06d}.png")
                output_index += 1

    actual_duration = round(output_index / rate, 3)
    return {"frames": output_index, "fps": rate, "duration": actual_duration, "scene_duration_total": round(duration_total, 3),
            "transition": {"type": transition_type, "duration_seconds": transition_seconds},
            "width": width, "height": height, "aspect": aspect, "output_dir": str(output)}

def encode_video(
    frame_dir: str | Path,
    output_file: str | Path,
    fps: int = 24,
    ffmpeg: str = "ffmpeg",
    narration: str | Path | None = None,
    background_music: str | Path | None = None,
    ambience: str | Path | None = None,
    music_volume: float = 0.14,
    ambience_volume: float = 0.08,
    procedural_bgm_mood: str | None = None,
) -> str:
    """Encode rendered frames and optionally mix narration, score and ambience.

    Background tracks loop to the video duration. When narration and music are
    both supplied, sidechain compression ducks the score under the voice.
    Set procedural_bgm_mood to dark_mystery, romantic_emotional or
    high_energy_scifi to synthesize a local score with FFmpeg; an explicit
    background_music file and procedural mood are mutually exclusive.
    Existing calls remain backwards compatible.
    """
    directory = Path(frame_dir).resolve()
    target = Path(output_file).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    tracks = []
    for label, value in (("narration", narration), ("background music", background_music),
                         ("ambience", ambience)):
        if value is None:
            tracks.append(None)
            continue
        audio_path = Path(value).resolve()
        if not audio_path.is_file():
            raise EngineError(f"{label} audio not found: {audio_path}")
        tracks.append(audio_path)
    music_level = _num(music_volume, "music_volume", 0)
    ambience_level = _num(ambience_volume, "ambience_volume", 0)
    if music_level > 1 or ambience_level > 1:
        raise EngineError("background audio volumes cannot exceed 1")

    generated_music = None
    if procedural_bgm_mood is not None:
        if background_music is not None:
            raise EngineError("choose either background_music or procedural_bgm_mood, not both")
        frame_count = sum(1 for _ in directory.glob("frame_*.png"))
        if frame_count <= 0:
            raise EngineError("cannot synthesize procedural BGM without rendered frames")
        if fps <= 0:
            raise EngineError("fps must be positive when generating procedural BGM")
        import os
        import tempfile
        fd, generated_music = tempfile.mkstemp(
            prefix="untraced-procedural-bgm-", suffix=".wav", dir=str(target.parent)
        )
        os.close(fd)
        try:
            generate_procedural_bgm(generated_music, frame_count / fps, procedural_bgm_mood, ffmpeg=ffmpeg)
        except Exception:
            Path(generated_music).unlink(missing_ok=True)
            raise
        tracks[1] = Path(generated_music)

    command = [
        ffmpeg, "-hide_banner", "-y", "-framerate", str(fps),
        "-i", str(directory / "frame_%06d.png"),
    ]
    input_indexes = {}
    for label, path in zip(("narration", "music", "ambience"), tracks):
        if path is None:
            continue
        if label != "narration":
            command.extend(["-stream_loop", "-1"])
        input_indexes[label] = len(input_indexes) + 1
        command.extend(["-i", str(path)])

    audio_labels = []
    filters = []
    if "narration" in input_indexes:
        voice_index = input_indexes["narration"]
        filters.append(f"[{voice_index}:a]aresample=48000,volume=1.0[voice]")
        audio_labels.append("[voice]")
    if "music" in input_indexes:
        music_index = input_indexes["music"]
        filters.append(f"[{music_index}:a]aresample=48000,volume={music_level}[music]")
        if "narration" in input_indexes:
            # Split narration: sidechaincompress consumes its sidechain input,
            # so keep a separate copy for the audible voice mix.
            filters.append("[voice]asplit=2[voice_sc][voice_mix]")
            filters.append(
                "[music][voice_sc]sidechaincompress=threshold=0.025:ratio=8:"
                "attack=20:release=320[ducked_music]"
            )
            filters.append("[voice_mix][ducked_music]amix=inputs=2:duration=longest:dropout_transition=2[mix0]")
            audio_labels = ["[mix0]"]
        else:
            audio_labels.append("[music]")
    if "ambience" in input_indexes:
        ambience_index = input_indexes["ambience"]
        filters.append(f"[{ambience_index}:a]aresample=48000,volume={ambience_level}[ambience]")
        audio_labels.append("[ambience]")
    if audio_labels:
        if len(audio_labels) == 1:
            filters.append(f"{audio_labels[0]}anull[aout]")
        else:
            inputs = "".join(audio_labels)
            filters.append(f"{inputs}amix=inputs={len(audio_labels)}:duration=longest:dropout_transition=2[aout]")
        command.extend(["-filter_complex", ";".join(filters), "-map", "0:v:0", "-map", "[aout]"])
    else:
        command.extend(["-map", "0:v:0"])
    command.extend([
        "-c:v", "libx264", *_ffmpeg_encoding_options(), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart", str(target),
    ])
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
        if not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError("FFmpeg did not create a valid MP4")
        return str(target)
    finally:
        if generated_music:
            Path(generated_music).unlink(missing_ok=True)
