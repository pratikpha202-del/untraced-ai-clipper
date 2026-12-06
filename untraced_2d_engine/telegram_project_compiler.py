"""Compile saved Telegram production checkpoints into the owned 2D renderer contract.

This adapter is deterministic and fail-closed. It joins approved narration/timing
checkpoints to independently authored backgrounds and character placements; it
never invents artwork or treats a full-scene image as a clean background plate.
"""
from __future__ import annotations

import math
from typing import Any


class TelegramProjectCompileError(ValueError):
    """Saved Telegram project is not ready for owned 2D scene rendering."""


def _finite_number(value: Any, label: str, *, minimum: float | None = None,
                   maximum: float | None = None) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise TelegramProjectCompileError(f"{label} must be numeric.") from exc
    if not math.isfinite(number):
        raise TelegramProjectCompileError(f"{label} must be finite.")
    if minimum is not None and number < minimum:
        if "duration" in label.lower() and number <= 0:
            raise TelegramProjectCompileError(f"{label} must be positive.")
        raise TelegramProjectCompileError(f"{label} is below its allowed minimum.")
    if maximum is not None and number > maximum:
        raise TelegramProjectCompileError(f"{label} exceeds its allowed maximum.")
    return number


def _validate_background(scene: dict[str, Any], number: int) -> None:
    background = scene.get("background")
    layers = scene.get("background_layers")
    if background is not None and (not isinstance(background, str) or not background.strip()):
        raise TelegramProjectCompileError(f"Scene {number} background must be a non-empty asset path.")
    if layers is not None:
        if not isinstance(layers, list):
            raise TelegramProjectCompileError(f"Scene {number} background_layers must be a list.")
        if not layers:
            raise TelegramProjectCompileError(f"Scene {number} background_layers cannot be empty.")
        for index, layer in enumerate(layers, 1):
            label = f"Scene {number} background layer {index}"
            if not isinstance(layer, dict) or not isinstance(layer.get("asset"), str) or not layer["asset"].strip():
                raise TelegramProjectCompileError(f"{label} requires a non-empty asset path.")
            _finite_number(layer.get("depth", 0.5), f"{label} depth", minimum=0, maximum=1)
            if "opacity" in layer:
                _finite_number(layer["opacity"], f"{label} opacity", minimum=0, maximum=1)
            if "scale" in layer:
                _finite_number(layer["scale"], f"{label} scale", minimum=0.000001)
    if not background and not layers:
        raise TelegramProjectCompileError(
            f"Scene {number} is missing an independently authored background plate."
        )


def _validate_sprites(sprites: Any, number: int) -> list[dict[str, Any]]:
    if not isinstance(sprites, list):
        raise TelegramProjectCompileError(f"Scene {number} sprites must be a list.")
    for index, sprite in enumerate(sprites, 1):
        label = f"Scene {number} sprite {index}"
        if not isinstance(sprite, dict):
            raise TelegramProjectCompileError(f"{label} must be an object.")
        character_id = sprite.get("character_id")
        asset = sprite.get("asset")
        rig = sprite.get("rig")
        if character_id is not None and (not isinstance(character_id, str) or not character_id.strip()):
            raise TelegramProjectCompileError(f"{label} character_id must be non-empty text.")
        if asset is not None and (not isinstance(asset, str) or not asset.strip()):
            raise TelegramProjectCompileError(f"{label} asset must be a non-empty path.")
        if rig is not None and not isinstance(rig, list):
            raise TelegramProjectCompileError(f"{label} rig must be a list.")
        if not character_id and not asset and not rig:
            raise TelegramProjectCompileError(
                f"{label} must reference a character_id, asset, or rig."
            )
        for key in ("x", "y", "scale", "rotation", "opacity"):
            if key in sprite:
                _finite_number(sprite[key], f"{label} {key}")
        if "scale" in sprite and float(sprite["scale"]) <= 0:
            raise TelegramProjectCompileError(f"{label} scale must be positive.")
        if "opacity" in sprite and not 0 <= float(sprite["opacity"]) <= 1:
            raise TelegramProjectCompileError(f"{label} opacity must be between 0 and 1.")
        if "depth" in sprite:
            _finite_number(sprite["depth"], f"{label} depth", minimum=0, maximum=1)
    return sprites


def _validate_motion_tracks(tracks: Any, number: int, duration: float) -> None:
    if tracks is None:
        return
    if not isinstance(tracks, list):
        raise TelegramProjectCompileError(f"Scene {number} motion_tracks must be a list.")
    for track_index, track in enumerate(tracks, 1):
        label = f"Scene {number} motion track {track_index}"
        if not isinstance(track, dict):
            raise TelegramProjectCompileError(f"{label} must be an object.")
        if not isinstance(track.get("target"), str) or not track["target"].strip():
            raise TelegramProjectCompileError(f"{label} requires a target.")
        keyframes = track.get("keyframes")
        if not isinstance(keyframes, list) or not keyframes:
            raise TelegramProjectCompileError(f"{label} requires keyframes.")
        previous_time = -1.0
        for frame_index, frame in enumerate(keyframes, 1):
            frame_label = f"{label} keyframe {frame_index}"
            if not isinstance(frame, dict):
                raise TelegramProjectCompileError(f"{frame_label} must be an object.")
            time = _finite_number(frame.get("time"), f"{frame_label} time", minimum=0)
            if time <= previous_time or time > duration:
                raise TelegramProjectCompileError(
                    f"{label} keyframe times must be strictly increasing within the scene."
                )
            previous_time = time
            for key in ("x", "y", "rotation", "scale", "opacity"):
                if key in frame:
                    _finite_number(frame[key], f"{frame_label} {key}")
            if "scale" in frame and float(frame["scale"]) <= 0:
                raise TelegramProjectCompileError(f"{frame_label} scale must be positive.")
            if "opacity" in frame and not 0 <= float(frame["opacity"]) <= 1:
                raise TelegramProjectCompileError(f"{frame_label} opacity must be between 0 and 1.")


def _attach_motion_tracks(scene: dict[str, Any], number: int) -> None:
    tracks = scene.get("motion_tracks") or []
    sprites = scene.get("sprites") or []
    by_target: dict[str, dict[str, Any]] = {}
    for sprite in sprites:
        for identifier in (sprite.get("id"), sprite.get("character_id")):
            if isinstance(identifier, str) and identifier.strip():
                if identifier in by_target and by_target[identifier] is not sprite:
                    raise TelegramProjectCompileError(
                        f"Scene {number} has ambiguous sprite target {identifier}."
                    )
                by_target[identifier] = sprite
    for track in tracks:
        target = track["target"]
        sprite = by_target.get(target)
        if sprite is None:
            raise TelegramProjectCompileError(
                f"Scene {number} motion track target {target} does not resolve to a sprite id or character_id."
            )
        if sprite.get("keyframes"):
            raise TelegramProjectCompileError(
                f"Scene {number} sprite {target} already has keyframes; use one motion source."
            )
        sprite["keyframes"] = track["keyframes"]
        if "easing" in track:
            if track["easing"] not in {"linear", "smoothstep"}:
                raise TelegramProjectCompileError(
                    f"Scene {number} motion track easing must be linear or smoothstep."
                )
            sprite["easing"] = track["easing"]


def compile_telegram_production_project(project: dict[str, Any]) -> dict[str, Any]:
    """Build a renderer manifest from saved Telegram scenes and authored visuals.

    Required production fields:
      scenes: ordered narration/timing checkpoints (scene, narration_beat,
              duration or start_time/end_time)
      animation_scene_authoring: {title?, fps?, scenes:[{scene, background?,
              background_layers?, sprites?, camera?, ...}]}

    Character assets are attached later by the private Drive asset handoff.
    """
    if not isinstance(project, dict):
        raise TelegramProjectCompileError("Saved Telegram project must be an object.")
    production = project.get("production")
    if not isinstance(production, dict):
        raise TelegramProjectCompileError("Saved Telegram production checkpoints are missing.")
    checkpoints = production.get("scenes")
    authoring = production.get("animation_scene_authoring")
    if not isinstance(checkpoints, list) or not checkpoints:
        raise TelegramProjectCompileError("Saved scene narration checkpoints are missing.")
    if not isinstance(authoring, dict) or not isinstance(authoring.get("scenes"), list):
        raise TelegramProjectCompileError("Independent animation scene authoring is not available.")
    authored = authoring["scenes"]
    if len(checkpoints) != len(authored) or not authored:
        raise TelegramProjectCompileError("Every saved narration scene must have exactly one authored animation scene.")

    def scene_number(item: dict[str, Any], label: str) -> int:
        try:
            number = int(item.get("scene"))
        except (TypeError, ValueError) as exc:
            raise TelegramProjectCompileError(f"{label} scene number must be an integer.") from exc
        if number < 1:
            raise TelegramProjectCompileError(f"{label} scene number must be positive.")
        return number

    checkpoint_map: dict[int, dict[str, Any]] = {}
    for item in checkpoints:
        if not isinstance(item, dict):
            raise TelegramProjectCompileError("Saved scene checkpoint must be an object.")
        number = scene_number(item, "Saved")
        if number in checkpoint_map:
            raise TelegramProjectCompileError(f"Duplicate saved scene checkpoint: {number}.")
        checkpoint_map[number] = item

    authored_map: dict[int, dict[str, Any]] = {}
    seen_ids: set[str] = set()
    for item in authored:
        if not isinstance(item, dict):
            raise TelegramProjectCompileError("Authored animation scene must be an object.")
        number = scene_number(item, "Authored")
        if number in authored_map:
            raise TelegramProjectCompileError(f"Duplicate authored animation scene: {number}.")
        scene_id = str(item.get("id") or f"scene-{number:03d}").strip()
        if not scene_id or scene_id in seen_ids:
            raise TelegramProjectCompileError(f"Authored scene {number} has a missing or duplicate id.")
        seen_ids.add(scene_id)
        authored_map[number] = item

    if set(checkpoint_map) != set(authored_map):
        raise TelegramProjectCompileError("Authored animation scenes do not match the saved narration scene numbers.")

    scenes = []
    for number in sorted(checkpoint_map):
        checkpoint = checkpoint_map[number]
        authored_scene = authored_map[number]
        narration = checkpoint.get("narration_beat")
        if not isinstance(narration, str) or not narration.strip():
            raise TelegramProjectCompileError(f"Scene {number} has no saved narration beat.")
        duration = authored_scene.get("duration", checkpoint.get("duration"))
        if duration is None and checkpoint.get("start_time") is not None and checkpoint.get("end_time") is not None:
            start = _finite_number(checkpoint["start_time"], f"Scene {number} start time", minimum=0)
            end = _finite_number(checkpoint["end_time"], f"Scene {number} end time", minimum=0)
            duration = end - start
        duration = _finite_number(duration, f"Scene {number} duration", minimum=0.000001)

        _validate_background(authored_scene, number)
        sprites = _validate_sprites(authored_scene.get("sprites", []), number)
        _validate_motion_tracks(authored_scene.get("motion_tracks"), number, duration)
        # Resolve motion to the keyframes consumed by the owned renderer.
        _attach_motion_tracks(authored_scene, number)
        plate_source = authored_scene.get("background_source")
        if sprites and plate_source == "full_scene_image":
            raise TelegramProjectCompileError(
                f"Scene {number} cannot overlay character rigs on a full-scene image."
            )
        camera = authored_scene.get("camera")
        if camera is not None and not isinstance(camera, dict):
            raise TelegramProjectCompileError(f"Scene {number} camera must be an object.")
        if isinstance(camera, dict):
            if "zoom" in camera:
                _finite_number(camera["zoom"], f"Scene {number} camera zoom", minimum=0.5, maximum=4)
            keyframes = camera.get("keyframes", [])
            if not isinstance(keyframes, list):
                raise TelegramProjectCompileError(f"Scene {number} camera keyframes must be a list.")
            previous_time = -1.0
            for index, keyframe in enumerate(keyframes, 1):
                if not isinstance(keyframe, dict):
                    raise TelegramProjectCompileError(f"Scene {number} camera keyframe {index} must be an object.")
                time = _finite_number(keyframe.get("time"), f"Scene {number} camera keyframe time", minimum=0)
                if time <= previous_time or time > duration:
                    raise TelegramProjectCompileError(
                        f"Scene {number} camera keyframe times must be strictly increasing within the scene."
                    )
                previous_time = time

        compiled = {
            key: value for key, value in authored_scene.items()
            if key not in {"scene", "duration", "background_source"}
        }
        compiled.update({
            "id": str(authored_scene.get("id") or f"scene-{number:03d}"),
            "duration": duration,
            "narration": narration,
            "sprites": sprites,
        })
        scenes.append(compiled)

    try:
        fps = int(authoring.get("fps", 24))
    except (TypeError, ValueError) as exc:
        raise TelegramProjectCompileError("Animation FPS must be an integer.") from exc
    if not 1 <= fps <= 60:
        raise TelegramProjectCompileError("Animation FPS must be between 1 and 60.")
    title = str(authoring.get("title") or project.get("topic") or "UNTRACED story").strip()
    if not title:
        raise TelegramProjectCompileError("Animation project title cannot be empty.")
    transition = authoring.get("transition") or {"type": "cut", "duration": 0}
    if not isinstance(transition, dict) or transition.get("type", "cut") not in {"cut", "crossfade"}:
        raise TelegramProjectCompileError("Animation transition must be cut or crossfade.")
    if "duration" in transition:
        _finite_number(transition["duration"], "Transition duration", minimum=0)
    return {
        "title": title,
        "fps": fps,
        "characters": authoring.get("characters") or {},
        "character_registry": authoring.get("character_registry") or [],
        "scenes": scenes,
        "transition": transition,
        "script_metadata": {
            "compiler": "telegram-production-checkpoint-bridge-v2",
            "narration_preserved": True,
            "scene_count": len(scenes),
            "source": "saved_telegram_production_checkpoints",
            "visual_contract_validated": True,
        },
    }
