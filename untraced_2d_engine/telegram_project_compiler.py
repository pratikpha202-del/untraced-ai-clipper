"""Compile saved Telegram production checkpoints into the owned 2D renderer contract.

This adapter is deliberately deterministic: it joins approved narration/timing
checkpoints to independently authored backgrounds and character placements.
It never treats a full scene image as a background plate or invents missing art.
"""
from __future__ import annotations

import math
from typing import Any


class TelegramProjectCompileError(ValueError):
    """Saved Telegram project is not ready for owned 2D scene rendering."""


def compile_telegram_production_project(project: dict[str, Any]) -> dict[str, Any]:
    """Build a renderer manifest from saved production scenes + scene authoring.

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
    for item in authored:
        if not isinstance(item, dict):
            raise TelegramProjectCompileError("Authored animation scene must be an object.")
        number = scene_number(item, "Authored")
        if number in authored_map:
            raise TelegramProjectCompileError(f"Duplicate authored animation scene: {number}.")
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
            try:
                duration = float(checkpoint["end_time"]) - float(checkpoint["start_time"])
            except (TypeError, ValueError) as exc:
                raise TelegramProjectCompileError(f"Scene {number} has invalid saved timing.") from exc
        try:
            duration = float(duration)
        except (TypeError, ValueError) as exc:
            raise TelegramProjectCompileError(f"Scene {number} is missing a valid duration checkpoint.") from exc
        if not math.isfinite(duration) or duration <= 0:
            raise TelegramProjectCompileError(f"Scene {number} duration must be positive and finite.")

        background = authored_scene.get("background")
        background_layers = authored_scene.get("background_layers")
        if not background and not background_layers:
            raise TelegramProjectCompileError(f"Scene {number} is missing an independently authored background plate.")
        sprites = authored_scene.get("sprites", [])
        if not isinstance(sprites, list):
            raise TelegramProjectCompileError(f"Scene {number} sprites must be a list.")
        # Explicitly reject using a complete scene image as a plate when a
        # character rig is also overlaid; that duplicates the character.
        scene_image = checkpoint.get("image_file_id")
        plate_source = authored_scene.get("background_source")
        if sprites and plate_source == "full_scene_image":
            raise TelegramProjectCompileError(f"Scene {number} cannot overlay character rigs on a full-scene image.")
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
        if background:
            compiled["background"] = background
        if background_layers:
            compiled["background_layers"] = background_layers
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
    return {
        "title": title,
        "fps": fps,
        "characters": authoring.get("characters") or {},
        "character_registry": authoring.get("character_registry") or [],
        "scenes": scenes,
        "transition": authoring.get("transition") or {"type": "cut", "duration": 0},
        "script_metadata": {
            "compiler": "telegram-production-checkpoint-bridge-v1",
            "narration_preserved": True,
            "scene_count": len(scenes),
            "source": "saved_telegram_production_checkpoints",
        },
    }
