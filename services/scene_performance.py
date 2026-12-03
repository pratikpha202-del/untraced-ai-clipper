"""Script-preserving scene performance compiler for UNTRACED.

This deterministic planning layer converts authored scene beats into synchronized
voice, acting and sound cues. It is not a TTS engine or physics renderer.
"""
from __future__ import annotations
from copy import deepcopy
from typing import Any

class PerformancePlanError(ValueError):
    """Raised when a scene-performance plan is inconsistent."""

EMOTIONS = {"neutral", "happy", "sad", "crying", "angry", "fear", "surprised", "romantic", "serious", "curious", "disgusted"}
VOICE_DIRECTIONS = {
    "neutral": {"energy": .45, "rate": 1.0, "pitch": 0.0, "texture": "natural"},
    "happy": {"energy": .75, "rate": 1.08, "pitch": .12, "texture": "bright"},
    "sad": {"energy": .30, "rate": .88, "pitch": -.08, "texture": "soft"},
    "crying": {"energy": .38, "rate": .82, "pitch": -.03, "texture": "unsteady"},
    "angry": {"energy": .90, "rate": 1.04, "pitch": .08, "texture": "tense"},
    "fear": {"energy": .48, "rate": 1.12, "pitch": .10, "texture": "shaky"},
    "surprised": {"energy": .82, "rate": 1.05, "pitch": .16, "texture": "alert"},
    "romantic": {"energy": .35, "rate": .92, "pitch": -.02, "texture": "warm"},
    "serious": {"energy": .58, "rate": .90, "pitch": -.06, "texture": "controlled"},
    "curious": {"energy": .52, "rate": 1.02, "pitch": .08, "texture": "questioning"},
    "disgusted": {"energy": .62, "rate": .94, "pitch": -.02, "texture": "strained"},
}
ACTING_DIRECTIONS = {
    "neutral": ("relaxed_face", "balanced_posture"),
    "happy": ("smile", "open_posture"),
    "sad": ("downcast_eyes", "shoulders_lowered"),
    "crying": ("tears_and_trembling_lips", "subtle_body_shake"),
    "angry": ("lowered_brows", "tense_posture"),
    "fear": ("wide_eyes", "defensive_posture"),
    "surprised": ("widened_eyes", "brief_freeze"),
    "romantic": ("soft_gaze", "gentle_posture"),
    "serious": ("focused_gaze", "controlled_posture"),
    "curious": ("raised_brows", "slight_forward_lean"),
    "disgusted": ("nose_and_brow_tension", "withdrawal"),
}
ENVIRONMENT_BEDS = {
    "college": ["campus_crowd", "distant_bell", "birds"],
    "classroom": ["room_tone", "fan", "distant_students"],
    "road": ["traffic", "wind", "distant_vehicles"],
    "rain": ["rain_bed", "water_drips", "distant_thunder"],
    "forest": ["wind_in_trees", "birds", "insects"],
    "home": ["indoor_room_tone", "household_ambience"],
    "market": ["crowd_murmur", "vendors", "street_traffic"],
    "hospital": ["quiet_corridor", "soft_equipment_beeps"],
    "night": ["night_ambience", "distant_insects"],
    "generic": ["environment_room_tone"],
}

def _number(value: Any, label: str, minimum: float | None = None, maximum: float | None = None) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise PerformancePlanError(f"{label} must be numeric") from exc
    if not math_is_finite(result):
        raise PerformancePlanError(f"{label} must be finite")
    if minimum is not None and result < minimum:
        raise PerformancePlanError(f"{label} must be >= {minimum}")
    if maximum is not None and result > maximum:
        raise PerformancePlanError(f"{label} must be <= {maximum}")
    return result

def math_is_finite(value: float) -> bool:
    return value == value and value not in (float("inf"), float("-inf"))

def validate_performance_project(project: dict[str, Any]) -> dict[str, Any]:
    """Validate exact, contiguous source spans; no maximum episode duration is imposed."""
    if not isinstance(project, dict):
        raise PerformancePlanError("project must be an object")
    script = project.get("original_script")
    if not isinstance(script, str) or not script:
        raise PerformancePlanError("original_script is required and cannot be empty")
    characters = project.get("characters")
    if not isinstance(characters, dict) or not characters:
        raise PerformancePlanError("characters must be a non-empty object")
    checked_characters = {}
    for cid, profile in characters.items():
        if not isinstance(cid, str) or not cid.strip() or not isinstance(profile, dict):
            raise PerformancePlanError("each character needs a non-empty ID and object profile")
        voice_id = str(profile.get("voice_id", "")).strip()
        if not voice_id:
            raise PerformancePlanError(f"{cid}.voice_id is required")
        checked_characters[cid] = {**deepcopy(profile), "voice_id": voice_id,
                                   "languages": list(profile.get("languages", ["mr"]))}
    scenes = project.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise PerformancePlanError("scenes must be a non-empty list")
    checked_scenes, cursor, seen = [], 0, set()
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            raise PerformancePlanError(f"scene {index} must be an object")
        sid = str(scene.get("id", f"scene_{index:03d}")).strip()
        if not sid or sid in seen:
            raise PerformancePlanError(f"scene {index} has a missing or duplicate id")
        seen.add(sid)
        start, end = scene.get("script_start"), scene.get("script_end")
        if isinstance(start, bool) or not isinstance(start, int):
            raise PerformancePlanError(f"{sid}.script_start must be an integer")
        if isinstance(end, bool) or not isinstance(end, int):
            raise PerformancePlanError(f"{sid}.script_end must be an integer")
        if start != cursor or end <= start or end > len(script):
            raise PerformancePlanError(f"{sid} script span must continue exactly at offset {cursor}")
        duration = _number(scene.get("duration_seconds"), f"{sid}.duration_seconds", .1)
        ids = scene.get("character_ids", [])
        if not isinstance(ids, list) or any(cid not in checked_characters for cid in ids):
            raise PerformancePlanError(f"{sid}.character_ids contains an unknown character")
        beats = scene.get("beats", [])
        if not isinstance(beats, list):
            raise PerformancePlanError(f"{sid}.beats must be a list")
        checked_beats = []
        beat_source_cursor = start
        for bi, beat in enumerate(beats, 1):
            if not isinstance(beat, dict):
                raise PerformancePlanError(f"{sid} beat {bi} must be an object")
            emotion = str(beat.get("emotion", "neutral")).lower()
            if emotion not in EMOTIONS:
                raise PerformancePlanError(f"unsupported emotion: {emotion}")
            begin = _number(beat.get("start_seconds", 0), "beat.start_seconds", 0, duration)
            finish = _number(beat.get("end_seconds", duration), "beat.end_seconds", begin, duration)
            intensity = _number(beat.get("intensity", .5), "beat.intensity", 0, 1)
            speaker = beat.get("speaker_id")
            if speaker is not None and speaker not in checked_characters:
                raise PerformancePlanError(f"{sid} has unknown speaker: {speaker}")
            targets = beat.get("reaction_character_ids", [])
            if not isinstance(targets, list) or any(t not in checked_characters for t in targets):
                raise PerformancePlanError(f"{sid} has unknown reaction character")
            beat_text = beat.get("text", "")
            if not isinstance(beat_text, str):
                raise PerformancePlanError(f"{sid} beat {bi}.text must be a string")
            source_start = source_end = None
            if beat_text:
                has_start, has_end = "script_start" in beat, "script_end" in beat
                if has_start != has_end:
                    raise PerformancePlanError(f"{sid} beat {bi} must provide both script_start and script_end")
                if has_start:
                    source_start, source_end = beat["script_start"], beat["script_end"]
                    if (isinstance(source_start, bool) or not isinstance(source_start, int)
                            or isinstance(source_end, bool) or not isinstance(source_end, int)):
                        raise PerformancePlanError(f"{sid} beat {bi} source offsets must be integers")
                    if source_start < start or source_end <= source_start or source_end > end:
                        raise PerformancePlanError(f"{sid} beat {bi} source offsets must stay inside its scene")
                    if source_start < beat_source_cursor:
                        raise PerformancePlanError(f"{sid} beat {bi} source text is out of order or overlaps")
                    if script[source_start:source_end] != beat_text:
                        raise PerformancePlanError(f"{sid} beat {bi} text does not match the original script at its source offsets")
                else:
                    source_start = script.find(beat_text, beat_source_cursor, end)
                    if source_start < 0:
                        raise PerformancePlanError(f"{sid} beat {bi} text is missing from or out of order in the original script")
                    source_end = source_start + len(beat_text)
                beat_source_cursor = source_end
            checked_beats.append({**deepcopy(beat), "emotion": emotion, "start_seconds": begin,
                                  "end_seconds": finish, "intensity": intensity,
                                  "speaker_id": speaker, "text": beat_text,
                                  "source_script_start": source_start, "source_script_end": source_end,
                                  "reaction_character_ids": list(dict.fromkeys(targets))})
        checked_scenes.append({**deepcopy(scene), "id": sid, "script_start": start, "script_end": end,
                               "duration_seconds": duration, "character_ids": list(dict.fromkeys(ids)),
                               "beats": checked_beats, "script_text": script[start:end]})
        cursor = end
    if cursor != len(script):
        raise PerformancePlanError(f"scene spans cover {cursor} of {len(script)} script characters; script would be omitted")
    return {**deepcopy(project), "original_script": script, "characters": checked_characters,
            "scenes": checked_scenes, "total_duration_seconds": sum(s["duration_seconds"] for s in checked_scenes),
            "script_character_count": len(script)}

def compile_scene_performance(project: dict[str, Any], scene_id: str) -> dict[str, Any]:
    """Compile voice, acting and environment cues for one validated scene."""
    checked = validate_performance_project(project)
    scene = next((item for item in checked["scenes"] if item["id"] == scene_id), None)
    if scene is None:
        raise PerformancePlanError(f"unknown scene id: {scene_id}")
    voice_cues, acting_cues = [], []
    for beat in scene["beats"]:
        emotion, intensity, speaker = beat["emotion"], beat["intensity"], beat["speaker_id"]
        voice = dict(VOICE_DIRECTIONS[emotion])
        voice.update({"energy": round(min(1, voice["energy"] * (.5 + intensity)), 3),
                      "rate": round(1 + (voice["rate"] - 1) * intensity, 3),
                      "pitch_shift": round(voice["pitch"] * intensity, 3)})
        if speaker:
            voice.update({"character_id": speaker, "voice_id": checked["characters"][speaker]["voice_id"],
                          "languages": checked["characters"][speaker]["languages"]})
        voice_cues.append({"start_seconds": beat["start_seconds"], "end_seconds": beat["end_seconds"],
                           "speaker_id": speaker, "emotion": emotion, "intensity": intensity,
                           "delivery": beat.get("delivery", "natural"), "voice_direction": voice,
                           "text": beat.get("text", ""),
                           "script_start": beat.get("source_script_start"),
                           "script_end": beat.get("source_script_end")})
        face, body = ACTING_DIRECTIONS[emotion]
        acting_cues.append({"start_seconds": beat["start_seconds"], "end_seconds": beat["end_seconds"],
                            "character_id": speaker, "reaction_character_ids": beat["reaction_character_ids"],
                            "emotion": emotion, "intensity": intensity, "facial_direction": face,
                            "body_direction": body, "action": beat.get("action", ""),
                            "reaction_delay_seconds": _number(beat.get("reaction_delay_seconds", .35),
                                                               "reaction_delay_seconds", 0, 5)})
    env = str(scene.get("environment", "generic")).lower()
    ambience = list(ENVIRONMENT_BEDS.get(env, ENVIRONMENT_BEDS["generic"]))
    ambience.extend(scene.get("sound_effects", []))
    return {"scene_id": scene_id, "script_start": scene["script_start"], "script_end": scene["script_end"],
            "script_text": scene["script_text"], "duration_seconds": scene["duration_seconds"],
            "voice_cues": voice_cues, "acting_cues": acting_cues,
            "ambience_layers": list(dict.fromkeys(ambience)),
            "music_direction": scene.get("music_direction", "follow_scene_emotion"),
            "preserve_character_voice_ids": {cid: checked["characters"][cid]["voice_id"]
                                             for cid in scene["character_ids"]}}

def compile_performance_project(project: dict[str, Any]) -> dict[str, Any]:
    """Compile all scenes in order while retaining the exact original script."""
    checked = validate_performance_project(project)
    return {"title": checked.get("title", "UNTRACED Performance Project"),
            "original_script": checked["original_script"],
            "script_character_count": checked["script_character_count"],
            "total_duration_seconds": checked["total_duration_seconds"],
            "scenes": [compile_scene_performance(checked, scene["id"]) for scene in checked["scenes"]]}
