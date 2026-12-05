"""Character identity locking and multi-character separation for UNTRACED scenes.

The compiler emits deterministic prompt metadata and rejects ambiguous spatial
assignments before a scene reaches the renderer. It does not claim to guarantee
pixel-perfect identity from a text prompt alone.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any


class CharacterSeparationError(ValueError):
    """Invalid character registry or ambiguous multi-character scene."""


ANTI_MIX_RULES = [
    "render every character as a separate individual with their own face and body",
    "never swap, blend, duplicate or merge faces, hair, clothing or limbs",
    "preserve each character's locked face shape, eye design, skin tone and body proportions",
    "keep character silhouettes and limbs clearly separated with natural visible spacing",
    "preserve each character's assigned outfit palette and scene-specific approved wardrobe",
]


def normalize_character_registry(registry: Any) -> dict[str, dict[str, Any]]:
    """Validate a list of character records and return an isolated ID-indexed map."""
    if not isinstance(registry, list) or not registry:
        raise CharacterSeparationError("character_registry must be a non-empty list")
    normalized: dict[str, dict[str, Any]] = {}
    for index, raw in enumerate(registry, 1):
        if not isinstance(raw, dict):
            raise CharacterSeparationError(f"character_registry item {index} must be an object")
        char_id = str(raw.get("char_id", "")).strip()
        if not char_id:
            raise CharacterSeparationError(f"character_registry item {index} requires char_id")
        if char_id in normalized:
            raise CharacterSeparationError(f"duplicate character id: {char_id}")
        signature = raw.get("visual_signature")
        if not isinstance(signature, (str, dict)) or not signature:
            raise CharacterSeparationError(f"{char_id} requires a visual_signature")
        position = str(raw.get("default_position", "")).strip()
        if not position:
            raise CharacterSeparationError(f"{char_id} requires default_position")
        normalized[char_id] = deepcopy(raw)
    return normalized


def compile_character_scene(
    scene: dict[str, Any],
    registry: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Attach locked signatures and a spatially separated engine prompt to a scene."""
    active = scene.get("active_characters", [])
    if not isinstance(active, list) or not all(isinstance(item, str) for item in active):
        raise CharacterSeparationError("active_characters must be a list of character IDs")
    if len(active) != len(set(active)):
        raise CharacterSeparationError("active_characters cannot contain duplicate IDs")
    unknown = [char_id for char_id in active if char_id not in registry]
    if unknown:
        raise CharacterSeparationError("unknown active character IDs: " + ", ".join(unknown))

    positions: dict[str, str] = {}
    locked_characters = []
    for char_id in active:
        profile = registry[char_id]
        position = str(profile["default_position"]).strip().lower()
        if position in positions:
            raise CharacterSeparationError(
                f"spatial collision: {positions[position]} and {char_id} both use '{position}'"
            )
        positions[position] = char_id
        locked_characters.append({
            "char_id": char_id,
            "label": profile.get("label", char_id),
            "visual_signature": deepcopy(profile["visual_signature"]),
            "frame_position": profile["default_position"],
            "identity_lock": True,
        })

    action = str(scene.get("action_and_framing", scene.get("visual_prompt", scene.get("action", "")))).strip()
    character_lines = [
        f"{item['char_id']} ({item['label']}): {item['visual_signature']}; position: {item['frame_position']}"
        for item in locked_characters
    ]
    prompt_parts = [
        "GLOBAL STYLE: modern 2D anime / semi-realistic illustration.",
        "SCENE ACTION AND FRAMING: " + (action or "Use the authored scene action and camera framing."),
        "LOCKED ACTIVE CHARACTERS: " + (" | ".join(character_lines) if character_lines else "No visible characters."),
        "ANTI-MIX: " + "; ".join(ANTI_MIX_RULES),
    ]
    result = deepcopy(scene)
    result["character_lock"] = {
        "active_characters": locked_characters,
        "spatial_assignments": positions,
        "anti_mix_rules": list(ANTI_MIX_RULES),
        "identity_preservation": True,
    }
    result["engine_prompt"] = " ".join(prompt_parts)
    return result
