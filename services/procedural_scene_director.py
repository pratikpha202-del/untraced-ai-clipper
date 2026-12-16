"""Compile approved story beats into deterministic, expressive 2D character animation.

This is a local rig director, not an image-to-video model. It animates pre-authored
transparent character parts; it never pretends camera movement is character motion.
"""
from __future__ import annotations

import re
from typing import Any

from services.animation_pipeline import validate_animation_project


class SceneDirectorError(ValueError):
    """Raised when a script cannot be mapped safely to prepared 2D assets."""


def _words(value: str) -> set[str]:
    text = str(value or "").lower()
    words = set(re.findall(r"[a-z0-9']+", text))
    # Scene actions and emotions may be authored in Marathi or Hindi. Map
    # common Devanagari forms to the same motion intents used by English prompts.
    equivalents = {
        "walk": ("चालत", "चालतो", "चालते", "चलत", "जाता", "जाते", "चलना", "चलता", "चलती"),
        "run": ("धावत", "पळत", "दौड़", "भागता", "भागती", "भागत"),
        "turn": ("वळतो", "वळते", "वळून", "मागे वळ", "मुड़ता", "मुड़ती", "मुड़कर"),
        "look": ("पाहतो", "पाहते", "बघतो", "बघते", "देखता", "देखती", "देखकर", "नजर",
                 "शोधतो", "शोधते", "शोधत", "तपासतो", "तपासते", "तपासत", "निरीक्षण", "बारकाईने पाह"),
        "sit": ("बसतो", "बसते", "बसला", "बसली", "बैठता", "बैठती", "बैठा", "बैठी"),
        "stand": ("उभा", "उभी", "उभे", "खड़ा", "खड़ी"),
        "afraid": ("घाबर", "भय", "डरता", "डरती", "डरकर"),
        "cry": ("रडतो", "रडते", "रडत", "रोता", "रोती", "आंसू", "अश्रू"),
        "smile": ("हसतो", "हसते", "हसत", "मुस्कुर", "हसरा"),
        "reach": ("उचलतो", "उचलते", "उचलला", "उचलली", "उघडतो", "उघडते", "उघडला", "उघडली", "हात पुढे", "स्पर्श कर", "घेण्यासाठी", "उचलून"),
        "hold": ("धरतो", "धरते", "धरला", "धरली", "हातात धर", "पकड़ता", "पकड़ती", "थामता", "वाचतो", "वाचते", "वाचत", "पढ़ता", "पढ़ती"),
        "wave": ("हात हलव", "हात हलवतो", "हात हलवते"),
        "rain": ("पाऊस", "पावस", "बारिश", "बरसात", "वर्षा"),
        "fog": ("धुक", "कोहरा", "धुंध"),
        "night": ("रात्र", "अंधार", "रात"),
        "phone": ("फोन", "मोबाईल", "मोबाइल"),
        "screen": ("स्क्रीन", "पडदा"),
        "message": ("मेसेज", "संदेश"),
        "push": ("जवळ ये", "जवळ", "करीब", "नजदीक"),
        "zoom": ("झूम", "जूम"),
        "out": ("दूर", "बाहर"),
        "left": ("डावीकडे", "बाईं ओर", "बाएं"),
        "right": ("उजवीकडे", "दाईं ओर", "दाएं"),
        "up": ("वर", "ऊपर"),
        "down": ("खाली", "नीचे"),
        "pan": ("पॅन", "पैन"),
        "surprise": ("दचक", "चकित", "आश्चर्य", "थक्क", "भांबाव"),
        "listen": ("ऐकतो", "ऐकते", "ऐकून", "कान देऊन", "आवाज ऐक"),
        "flinch": ("दचकून", "दचकतो", "दचकते", "चमकतो", "चमकते"),
        "point": ("बोट दाखव", "बोट दाखवतो", "बोट दाखवते", "दाखवतो", "दाखवते"),
        "kneel": ("गुडघे टेक", "गुडघ्यावर", "गुडघे टेकतो", "गुडघे टेकते"),
        "pick": ("उचलतो", "उचलते", "उचलून", "हातात घेतो", "हातात घेते"),
        "read": ("वाचतो", "वाचते", "वाचत", "पढ़ता", "पढ़ती"),
        "open": ("उघडतो", "उघडते", "उघडला", "उघडली", "खोलता", "खोलती"),
        "close": ("बंद करतो", "बंद करते", "बंद केला", "बंद केली"),
        "tilt": ("टिल्ट", "झुका", "झुकवा"),
    }
    for intent, tokens in equivalents.items():
        if any(token in text for token in tokens):
            words.add(intent)
    return words


def _track(duration: float, start: dict[str, float], end: dict[str, float],
           *, start_at: float = 0.0, end_at: float | None = None) -> list[dict[str, float]]:
    finish = duration if end_at is None else min(duration, end_at)
    begin = max(0.0, min(finish, start_at))
    return [{"time": round(begin, 3), **start}, {"time": round(finish, 3), **end}]


def _part_role(part: dict[str, Any]) -> str:
    return str(part.get("role") or part.get("id") or "").lower().replace("-", "_")


def _has(role: str, *tokens: str) -> bool:
    return any(token in role for token in tokens)


def _blink_timeline(
    duration: float, open_state: str, half_state: str | None = None, fps: int = 24,
) -> list[dict[str, Any]]:
    """Schedule frame-aware blinks with at least two frames for each authored pose."""
    if not 1 <= int(fps) <= 60:
        raise SceneDirectorError("blink fps must be between 1 and 60")
    frame_cushion = 2.0 / int(fps)
    events: list[dict[str, Any]] = [{"time": 0.0, "state": open_state}]
    at = 1.35
    gaps = (2.9, 3.6, 3.1, 4.0)
    index = 0
    while at + frame_cushion * (3 if half_state else 1) < duration - 0.2:
        if half_state:
            events.extend([
                {"time": round(at, 5), "state": half_state},
                {"time": round(at + frame_cushion, 5), "state": "closed"},
                {"time": round(at + frame_cushion * 2, 5), "state": half_state},
                {"time": round(at + frame_cushion * 3, 5), "state": open_state},
            ])
        else:
            events.extend([
                {"time": round(at, 5), "state": "closed"},
                {"time": round(at + frame_cushion, 5), "state": open_state},
            ])
        at += gaps[index % len(gaps)]
        index += 1
    return events


def _camera_motion(description: str, duration: float, scene_index: int = 0) -> dict[str, Any]:
    """Compile authored camera directions, with deterministic subtle motion as a safe default."""
    words = _words(description)
    start = {"time": 0.0, "x": 0.0, "y": 0.0, "scale": 1.0}
    end = {"time": duration, "x": 0.0, "y": 0.0, "scale": 1.0}
    explicitly_static = bool(words & {"static", "locked", "tripod", "still"})
    if "push" in words or ("zoom" in words and "in" in words):
        end["scale"] = 1.08
    elif "pull" in words or "back" in words or ("zoom" in words and "out" in words):
        start["scale"] = 1.08
    if "left" in words: end["x"] = -36.0
    elif "right" in words: end["x"] = 36.0
    if "up" in words: end["y"] = -24.0
    elif "down" in words: end["y"] = 24.0
    has_authored_motion = (
        end["scale"] != 1.0 or start["scale"] != 1.0
        or end["x"] != 0.0 or end["y"] != 0.0
    )
    # Generic "wide shot"/"medium shot" directions previously produced a frozen
    # frame. Cycle restrained camera moves unless the director explicitly locks it.
    if not explicitly_static and not has_authored_motion:
        mode = int(scene_index) % 4
        if mode == 0:
            end["scale"] = 1.045
        elif mode == 1:
            end["x"] = 16.0
        elif mode == 2:
            start["scale"] = 1.045
        else:
            end["x"] = -16.0
    return {"parallax_pixels": 10, "easing": "smoothstep", "keyframes": [start, end]}


def _character_motion(rig: list[dict[str, Any]], scene: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return part transforms and expression-state timelines for one prepared character."""
    duration = float(scene["duration_seconds"])
    words = _words(" ".join((scene["action"], scene["emotion"], scene["visual_description"])))
    part_motion: dict[str, Any] = {}
    part_states: dict[str, Any] = {}

    surprise = bool(words & {"shock", "shocked", "surprise", "surprised", "freeze", "freezes", "stunned", "flinch"})
    concern = bool(words & {"concern", "worried", "worry", "anxious", "fear", "afraid", "nervous", "pensive"})
    smile = bool(words & {"smile", "smiles", "smiling", "happy", "joy", "laugh", "laughs", "laughter"})
    phone = bool(words & {"phone", "screen", "scroll", "scrolling", "message", "text", "notification"})
    turn = bool(words & {"turn", "turns", "turning", "look", "looks", "looking", "glance", "glances", "gaze", "listen"})
    tap = bool(words & {"tap", "taps", "tapping", "touch", "touches", "press", "presses"})
    walk = bool(words & {"walk", "walks", "walking", "run", "runs", "running"})
    reach = bool(words & {"reach", "reaches", "reaching", "lift", "lifts", "lifting", "raise", "raises", "open", "opens", "opening", "pick", "picks", "picking", "take", "takes", "taking", "touch", "touches", "point"})
    hold = bool(words & {"hold", "holds", "holding", "grip", "grips", "carry", "carries", "carrying"})

    for part in rig:
        pid = str(part.get("id", ""))
        role = _part_role(part)
        if not pid:
            continue
        if _has(role, "head", "neck"):
            angle = -4.0 if turn else (2.5 if concern else 0.0)
            if surprise:
                angle = -1.5
            part_motion[pid] = {"easing": "smoothstep", "keyframes": [
                {"time": 0.0, "rotation": 0.0, "y": 0.0},
                {"time": round(duration * 0.32, 3), "rotation": angle, "y": -1.5},
                {"time": round(duration * 0.68, 3), "rotation": angle * 0.45, "y": 0.5},
                {"time": duration, "rotation": angle, "y": 0.0},
            ]}
        elif _has(role, "torso", "body", "chest"):
            # Gentle breathing with a slight action accent; not a whole-body bob loop.
            lift = 2.2 if not walk else 3.2
            part_motion[pid] = {"easing": "smoothstep", "keyframes": [
                {"time": 0.0, "y": 0.0},
                {"time": round(duration * 0.22, 3), "y": -lift},
                {"time": round(duration * 0.48, 3), "y": 0.0},
                {"time": round(duration * 0.73, 3), "y": -lift * 0.72},
                {"time": duration, "y": 0.0},
            ]}
        elif _has(role, "arm", "hand"):
            if phone and (("right" in role) or ("phone" in role) or role == "hand" or hold):
                angle = -10.0 if reach else (-4.0 if turn else -2.0)
                part_motion[pid] = {"easing": "smoothstep", "keyframes": [
                    {"time": 0.0, "rotation": 0.0},
                    {"time": round(duration * 0.22, 3), "rotation": angle},
                    {"time": round(duration * 0.52, 3), "rotation": angle + (3.0 if tap else 0.0)},
                    {"time": round(duration * 0.76, 3), "rotation": angle},
                    {"time": duration, "rotation": angle},
                ]}
            elif walk:
                side = -1.0 if "left" in role else 1.0
                part_motion[pid] = {"easing": "smoothstep", "keyframes": [
                    {"time": 0.0, "rotation": -7.0 * side},
                    {"time": round(duration * 0.25, 3), "rotation": 5.0 * side},
                    {"time": round(duration * 0.5, 3), "rotation": 7.0 * side},
                    {"time": round(duration * 0.75, 3), "rotation": -5.0 * side},
                    {"time": duration, "rotation": -7.0 * side},
                ]}
            elif reach or hold:
                target_rotation = -13.0 if reach else -6.0
                part_motion[pid] = {"easing": "smoothstep", "keyframes": _track(
                    duration, {"rotation": 0.0}, {"rotation": target_rotation}, start_at=0.18,
                    end_at=duration * 0.62)}
        elif _has(role, "leg", "foot"):
            if walk:
                side = -1.0 if "left" in role else 1.0
                part_motion[pid] = {"easing": "smoothstep", "keyframes": [
                    {"time": 0.0, "rotation": -10.0 * side, "y": 0.0},
                    {"time": round(duration * 0.25, 3), "rotation": 8.0 * side, "y": -3.0},
                    {"time": round(duration * 0.5, 3), "rotation": 10.0 * side, "y": 0.0},
                    {"time": round(duration * 0.75, 3), "rotation": -8.0 * side, "y": -3.0},
                    {"time": duration, "rotation": -10.0 * side, "y": 0.0},
                ]}
        elif _has(role, "hair", "fringe", "bang", "hood_string", "hoodie_string"):
            amplitude = 2.0 if turn or walk else 1.1
            part_motion[pid] = {"easing": "smoothstep", "keyframes": [
                {"time": 0.0, "rotation": -amplitude},
                {"time": round(duration * 0.33, 3), "rotation": amplitude},
                {"time": round(duration * 0.66, 3), "rotation": -amplitude * 0.55},
                {"time": duration, "rotation": amplitude * 0.35},
            ]}
        elif _has(role, "eye", "eyes", "eyelid"):
            states = part.get("states") or {}
            if "closed" in states and ("open" in states or "default" in states):
                open_state = "open" if "open" in states else "default"
                half_state = next((name for name in ("half", "half_closed", "half-closed") if name in states), None)
                part_states[pid] = _blink_timeline(
                    duration, open_state, half_state, int(scene.get("fps", 24))
                )
        elif _has(role, "mouth", "lips") and part.get("states"):
            states = part["states"]
            if "open" in states and "closed" in states:
                # Emotional mouth poses only. Voiceover is not falsely treated as dialogue lip-sync.
                open_at = duration * (0.56 if surprise else 0.34)
                part_states[pid] = [
                    {"time": 0.0, "state": "closed"},
                    {"time": round(open_at, 3), "state": "open" if smile or surprise else "closed"},
                    {"time": round(min(duration, open_at + 0.22), 3), "state": "closed"},
                    {"time": round(duration * 0.84, 3), "state": "open" if smile else "closed"},
                    {"time": duration, "state": "closed"},
                ]

    return part_motion, part_states


def _scene_staging_positions(character_ids: list[str], speaker_id: str = "") -> dict[str, float]:
    """Place every cast member on a distinct ground-plane anchor; keep the speaker readable."""
    ids = list(dict.fromkeys(str(value) for value in character_ids))
    if not ids:
        return {}
    active = speaker_id if speaker_id in ids else ""
    ordered = ([active] if active else []) + [item for item in ids if item != active]
    count = len(ordered)
    if count == 1:
        offsets = [0]
    elif count == 2:
        offsets = [-185, 185]
    else:
        step = min(205, 820 / max(1, count - 1))
        if active:
            offsets = [0]
            for index in range(1, count):
                magnitude = ((index + 1) // 2) * step
                offsets.append(-magnitude if index % 2 else magnitude)
        else:
            offsets = [(index - (count - 1) / 2) * step for index in range(count)]
    return {character_id: round(540 + offsets[index], 2) for index, character_id in enumerate(ordered)}


def compile_owned_scene_project(
    animation_plan: dict[str, Any],
    *,
    scene_backgrounds: dict[str, str],
    character_rigs: dict[str, dict[str, Any]],
    fps: int = 24,
) -> dict[str, Any]:
    """Build the JSON contract consumed by the owned local renderer.

    Character art must be supplied as transparent separated parts; a flattened
    PNG cannot reveal hidden anatomy and is intentionally rejected.
    """
    checked = validate_animation_project(animation_plan)
    if not isinstance(scene_backgrounds, dict):
        raise SceneDirectorError("scene_backgrounds must map scene IDs to local background assets")
    if not isinstance(character_rigs, dict):
        raise SceneDirectorError("character_rigs must map character IDs to prepared rig definitions")
    if not 1 <= int(fps) <= 60:
        raise SceneDirectorError("fps must be between 1 and 60")

    for scene_index, scene in enumerate(checked["scenes"]):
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
        roles = [_part_role(part) for part in rig]
        def has_role(*tokens: str) -> bool:
            return any(_has(role, *tokens) for role in roles)
        required = {
            "head": has_role("head"), "torso": has_role("torso", "body", "chest"),
            "left arm": any("arm" in role and "left" in role for role in roles),
            "right arm": any("arm" in role and "right" in role for role in roles),
            "left leg": any("leg" in role and "left" in role for role in roles),
            "right leg": any("leg" in role and "right" in role for role in roles),
            "eyes": has_role("eye", "eyes"), "mouth": has_role("mouth", "lips"),
            # The production 16-part contract keeps hair attached to the head;
            # a separate hair sprite is optional.
            "hair": has_role("hair", "fringe", "bang") or has_role("head"),
        }
        missing = [name for name, present in required.items() if not present]
        if missing:
            raise SceneDirectorError(f"character {character_id} rig is incomplete; missing: {', '.join(missing)}")
        eyes = next(part for part in rig if _has(_part_role(part), "eye", "eyes"))
        mouth = next(part for part in rig if _has(_part_role(part), "mouth", "lips"))
        eye_states, mouth_states = eyes.get("states") or {}, mouth.get("states") or {}
        if not (("open" in eye_states or "default" in eye_states) and "closed" in eye_states):
            raise SceneDirectorError(f"character {character_id} eyes need open/default and closed image states")
        if not {"open", "closed"}.issubset(set(mouth_states)):
            raise SceneDirectorError(f"character {character_id} mouth needs open and closed image states")
        characters[character_id] = {
            "identity_lock": True,
            "rig": [dict(part) for part in rig],
            "ik_chains": [dict(chain) for chain in (definition.get("ik_chains") or [])],
        }

    scenes_out = []
    for scene in checked["scenes"]:
        sprites = []
        speaker_id = str(scene.get("speaker_id") or "").strip()
        staging = _scene_staging_positions(scene["character_ids"], speaker_id)
        group_scale = 1.0 if len(scene["character_ids"]) <= 1 else max(0.72, 1.02 - 0.055 * (len(scene["character_ids"]) - 1))
        shot_scale = {"wide": 0.84, "medium": 1.0, "close_up": 1.12}.get(scene.get("shot_type"), 1.0)
        if len(scene["character_ids"]) > 1:
            shot_scale = min(shot_scale, 0.92)
        for character_id in scene["character_ids"]:
            definition = character_rigs[character_id]
            part_motion, part_states = _character_motion(definition["rig"], scene)
            placement = definition.get("placement") or {}
            authored_scale = float(placement.get("scale", 1.0))
            sprites.append({
                "character_id": character_id,
                "x": float(
                    staging.get(character_id, placement.get("x", 540))
                    if len(scene["character_ids"]) > 1 else placement.get("x", 540)
                ),
                "y": float(placement.get("y", 1080)),
                "scale": authored_scale * shot_scale * group_scale * (1.04 if character_id == speaker_id else 0.96 if speaker_id else 1.0),
                "speaker_active": character_id == speaker_id,
                "part_motion": part_motion,
                "part_states": part_states,
            })
        words = _words(scene["visual_description"] + " " + scene["action"])
        effects: dict[str, Any] = {}
        if words & {"rain", "raining", "storm", "drizzle"}:
            effects["rain"] = {"count": 180, "speed": 330, "opacity": 68, "length": 20, "seed": 19}
        if words & {"phone", "screen", "moonlight", "glow", "notification"}:
            effects["glow"] = [{
                "x_ratio": 0.5, "y_ratio": 0.53, "radius": 145, "period": 2.6,
                "opacity": 42, "color": [95, 174, 255],
            }]
        scene_out = {
            "id": scene["id"], "duration": scene["duration_seconds"],
            "background": scene_backgrounds[scene["id"]], "sprites": sprites,
            "camera": _camera_motion(scene["camera"], float(scene["duration_seconds"]), scene_index),
            "effects": effects,
            "dialogue": scene.get("dialogue") or scene.get("narration", ""),
            "subtitle": scene.get("subtitle", True),
            "speaker": scene.get("speaker", ""),
            "speaker_id": speaker_id,
            "location_id": scene.get("location_id", ""),
            "location_name": scene.get("location_name", ""),
            "environment_lock": scene.get("environment_lock", ""),
            "world_theme": scene.get("world_theme", checked.get("world_theme", "modern_urban")),
            "shot_type": scene.get("shot_type", ""),
            "transition_in": scene["transition_in"],
        }
        if scene.get("transition_duration_seconds") is not None:
            scene_out["transition_in"] = {
                "type": scene["transition_in"],
                "duration": scene["transition_duration_seconds"],
            }
        scenes_out.append(scene_out)

    return {
        "title": checked["title"], "fps": int(fps),
        "aspect_ratio": checked["aspect_ratio"],
        "story_title": checked.get("story_title", ""),
        "era": checked.get("era", ""),
        "world_theme": checked.get("world_theme", "modern_urban"),
        "characters": characters,
        "scenes": scenes_out, "transition": {"type": "crossfade", "duration": 0.18},
    }
