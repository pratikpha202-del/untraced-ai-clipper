"""Compile approved story beats into owned, deterministic 2D character animation.

This is a local animation director, not an image-to-video model. It animates
pre-authored transparent character rigs and scene backgrounds with timed body,
head, hand, eye and secondary-motion tracks. It never calls a hosted AI API.
"""
from __future__ import annotations

import re
from typing import Any

from services.animation_pipeline import validate_animation_project


class SceneDirectorError(ValueError):
    """Raised when a script cannot be mapped safely to prepared 2D assets."""


def _words(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", value.lower()))


def _track(duration: float, start: dict[str, float], end: dict[str, float],
           *, start_at: float = 0.0, end_at: float | None = None) -> list[dict[str, float]]:
    finish = duration if end_at is None else min(duration, end_at)
    begin = max(0.0, min(finish, start_at))
    return [{"time": round(begin, 3), **start}, {"time": round(finish, 3), **end}]


def _part_role(part: dict[str, Any]) -> str:
    return str(part.get("role") or part.get("id") or "").lower().replace("-", "_")


def _has(role: str, *tokens: str) -> bool:
    return any(token in role for token in tokens)


def _character_motion(rig: list[dict[str, Any]], scene: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return part-motion tracks and expression-state tracks for one character."""
    duration = float(scene["duration_seconds"])
    words = _words(" ".join((scene["action"], scene["emotion"], scene["visual_description"])))
    part_motion: dict[str, Any] = {}
    part_states: dict[str, Any] = {}

    surprise = bool(words & {"shock", "shocked", "surprise", "surprised", "freeze", "freezes", "stunned"})
    concern = bool(words & {"concern", "worried", "worry", "anxious", "fear", "afraid", "nervous"})
    smile = bool(words & {"smile", "smiles", "smiling", "happy", "joy", "laugh", "laughs"})
    phone = bool(words & {"phone", "screen", "scroll", "scrolling", "message", "text", "notification"})
    turn = bool(words & {"turn", "turns", "turning", "look", "looks", "looking", "glance", "glances"})
    tap = bool(words & {"tap", "taps", "tapping", "touch", "touches", "press", "presses"})
    walk = bool(words & {"walk", "walks", "walking", "run", "runs", "running"})
    reach = bool(words & {"reach", "reaches", "reaching", "lift", "lifts", "lifting", "raise", "raises"})

    for part in rig:
        pid = str(part.get("id", ""))
        role = _part_role(part)
        if not pid:
            continue
        if _has(role, "head", "neck"):
            rotation = -5.0 if turn else (3.0 if concern else 0.0)
            if surprise:
                rotation = -2.0
            if rotation:
                part_motion[pid] = {"keyframes": _track(duration, {"rotation": 0.0}, {"rotation": rotation}, start_at=0.15)}
            else:
                part_motion[pid] = {"keyframes": [
                    {"time": 0.0, "y": 0.0}, {"time": duration * 0.5, "y": -2.0},
                    {"time": duration, "y": 0.0},
                ]}
        elif _has(role, "torso", "body", "chest"):
            amplitude = 5.0 if walk else 2.5
            part_motion[pid] = {"keyframes": [
                {"time": 0.0, "y": 0.0}, {"time": duration * 0.25, "y": -amplitude},
                {"time": duration * 0.5, "y": 0.0}, {"time": duration * 0.75, "y": -amplitude},
                {"time": duration, "y": 0.0},
            ]}
        elif _has(role, "arm", "hand"):
            if phone and ("right" in role or "phone" in role or role == "hand"):
                angle = -9.0 if reach else -3.0
                part_motion[pid] = {"keyframes": [
                    {"time": 0.0, "rotation": 0.0},
                    {"time": duration * 0.25, "rotation": angle},
                    {"time": duration * 0.55, "rotation": angle + (4.0 if tap else 0.0)},
                    {"time": duration, "rotation": angle},
                ]}
            elif walk:
                part_motion[pid] = {"keyframes": [
                    {"time": 0.0, "rotation": -5.0}, {"time": duration * 0.5, "rotation": 5.0},
                    {"time": duration, "rotation": -5.0},
                ]}
            elif reach and _has(role, "left", "right", "arm", "hand"):
                part_motion[pid] = {"keyframes": _track(duration, {"rotation": 0.0}, {"rotation": -14.0}, start_at=0.2)}
        elif _has(role, "leg", "foot"):
            if walk:
                side = -1.0 if "left" in role else 1.0
                part_motion[pid] = {"keyframes": [
                    {"time": 0.0, "rotation": -7.0 * side},
                    {"time": duration * 0.5, "rotation": 7.0 * side},
                    {"time": duration, "rotation": -7.0 * side},
                ]}
        elif _has(role, "hair", "fringe", "bang", "hood_string", "hoodie_string"):
            part_motion[pid] = {"keyframes": [
                {"time": 0.0, "rotation": -1.5}, {"time": duration * 0.5, "rotation": 1.5},
                {"time": duration, "rotation": -1.5},
            ]}
        elif _has(role, "eye", "eyes"):
            states = part.get("states") or {}
            if "closed" in states and ("open" in states or "default" in states):
                open_state = "open" if "open" in states else "default"
                part_states[pid] = [
                    {"time": 0.0, "state": open_state},
                    {"time": round(duration * 0.42, 3), "state": "closed"},
                    {"time": round(duration * 0.49, 3), "state": open_state},
                ]
        elif _has(role, "mouth", "lips") and part.get("states"):
            states = part["states"]
            if "open" in states and "closed" in states:
                part_states[pid] = [
                    {"time": 0.0, "state": "closed"},
                    {"time": round(duration * 0.18, 3), "state": "open"},
                    {"time": round(duration * 0.27, 3), "state": "closed"},
                    {"time": round(duration * 0.58, 3), "state": "open" if smile or surprise else "closed"},
                    {"time": round(duration * 0.72, 3), "state": "closed"},
                ]

    return part_motion, part_states


def compile_owned_scene_project(
    animation_plan: dict[str, Any],
    *,
    scene_backgrounds: dict[str, str],
    character_rigs: dict[str, dict[str, Any]],
    fps: int = 24,
) -> dict[str, Any]:
    """Build the exact JSON contract consumed by untraced_2d_engine.render_project.

    Asset paths are relative to the project JSON directory. Each character rig
    must be pre-authored from transparent separated layers; a flattened image
    is deliberately rejected as it cannot produce anatomically valid limb motion.
    """
    checked = validate_animation_project(animation_plan)
    if not isinstance(scene_backgrounds, dict):
        raise SceneDirectorError("scene_backgrounds must map scene IDs to local background assets")
    if not isinstance(character_rigs, dict):
        raise SceneDirectorError("character_rigs must map character IDs to prepared rig definitions")
    if not 1 <= int(fps) <= 60:
        raise SceneDirectorError("fps must be between 1 and 60")

    for scene in checked["scenes"]:
        if not scene_backgrounds.get(scene["id"]):
            raise SceneDirectorError(f"{scene['id']} needs a prepared background image asset")
        for character_id in scene["character_ids"]:
            definition = character_rigs.get(character_id)
            if not isinstance(definition, dict) or not isinstance(definition.get("rig"), list) or not definition["rig"]:
                raise SceneDirectorError(
                    f"{scene['id']} needs a separated transparent rig for character {character_id}; "
                    "a flattened reference image cannot be safely puppet-animated"
                )

    characters: dict[str, Any] = {}
    for character_id in checked["characters"]:
        definition = character_rigs[character_id]
        rig = definition["rig"]
        if not all(isinstance(part, dict) and part.get("id") and part.get("asset") for part in rig):
            raise SceneDirectorError(f"character {character_id} rig parts require unique ids and asset paths")
        part_ids = [str(part["id"]) for part in rig]
        if len(part_ids) != len(set(part_ids)):
            raise SceneDirectorError(f"character {character_id} rig part ids must be unique")
        roles = [str(part.get("role") or part.get("id") or "").lower().replace("-", "_") for part in rig]
        def has_role(*tokens: str) -> bool:
            return any(any(token in role for token in tokens) for role in roles)
        required = {
            "head": has_role("head"),
            "torso": has_role("torso", "body", "chest"),
            "left arm": any("arm" in role and "left" in role for role in roles),
            "right arm": any("arm" in role and "right" in role for role in roles),
            "left leg": any("leg" in role and "left" in role for role in roles),
            "right leg": any("leg" in role and "right" in role for role in roles),
            "eyes": has_role("eye", "eyes"),
            "mouth": has_role("mouth", "lips"),
            "hair": has_role("hair", "fringe", "bang"),
        }
        missing = [name for name, present in required.items() if not present]
        if missing:
            raise SceneDirectorError(
                f"character {character_id} rig is incomplete; missing: {', '.join(missing)}"
            )
        eyes = next(part for part in rig if any(token in str(part.get("role") or part.get("id") or "").lower() for token in ("eye", "eyes")))
        mouth = next(part for part in rig if any(token in str(part.get("role") or part.get("id") or "").lower() for token in ("mouth", "lips")))
        eye_states, mouth_states = eyes.get("states") or {}, mouth.get("states") or {}
        if not (("open" in eye_states or "default" in eye_states) and "closed" in eye_states):
            raise SceneDirectorError(f"character {character_id} eyes need open/default and closed image states")
        if not {"open", "closed"}.issubset(set(mouth_states)):
            raise SceneDirectorError(f"character {character_id} mouth needs open and closed image states")
        characters[character_id] = {
            "identity_lock": True,
            "rig": [dict(part) for part in rig],
        }

    scenes_out = []
    for scene in checked["scenes"]:
        sprites = []
        for character_id in scene["character_ids"]:
            definition = character_rigs[character_id]
            rig = definition["rig"]
            part_motion, part_states = _character_motion(rig, scene)
            placement = definition.get("placement") or {}
            sprite: dict[str, Any] = {
                "character_id": character_id,
                "x": float(placement.get("x", 540)),
                "y": float(placement.get("y", 1080)),
                "scale": float(placement.get("scale", 1.0)),
                "part_motion": part_motion,
                "part_states": part_states,
            }
            sprites.append(sprite)
        words = _words(scene["visual_description"] + " " + scene["action"])
        effects: dict[str, Any] = {}
        if words & {"rain", "raining", "storm", "drizzle"}:
            effects["rain"] = {"count": 180, "speed": 330, "opacity": 68, "length": 20, "seed": 19}
        if words & {"phone", "screen", "moonlight", "glow", "notification"}:
            effects["glow"] = [{
                "x": 540, "y": 980, "radius": 145, "period": 2.6,
                "opacity": 42, "color": [95, 174, 255],
            }]
        camera = {"parallax_pixels": 10 if len(words) else 0}
        scenes_out.append({
            "id": scene["id"],
            "duration": scene["duration_seconds"],
            "background": scene_backgrounds[scene["id"]],
            "sprites": sprites,
            "camera": camera,
            "effects": effects,
        })

    return {
        "title": checked["title"],
        "fps": int(fps),
        "aspect_ratio": checked["aspect_ratio"],
        "characters": characters,
        "scenes": scenes_out,
        "transition": {"type": "crossfade", "duration": 0.18},
    }
