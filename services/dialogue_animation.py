"""Character-specific dialogue mouth animation on the owned 2D timeline."""
from __future__ import annotations

from typing import Any


def apply_dialogue_speaker_mouth_tracks(animation_project: dict[str, Any], voice: dict[str, Any]) -> int:
    """Apply each character's own measured dialogue interval to that character's mouth rig."""
    segments = voice.get("dialogue_timeline") if isinstance(voice, dict) else None
    if not isinstance(segments, list) or not segments:
        return 0
    elapsed = 0.0
    applied = 0
    for scene in animation_project.get("scenes") or []:
        try:
            duration = float(scene.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0:
            continue
        for sprite in scene.get("sprites") or []:
            character_id = str(sprite.get("character_id") or "")
            definition = (animation_project.get("characters") or {}).get(character_id) or {}
            rig = definition.get("rig") or []
            mouth = next((part for part in rig if isinstance(part, dict)
                          and str(part.get("id", "")).lower() in {"mouth", "lips"}), None)
            states = mouth.get("states") if isinstance(mouth, dict) else None
            if not isinstance(states, dict) or not {"closed", "open"}.issubset(states):
                continue
            events = []
            for segment in segments:
                if not isinstance(segment, dict) or str(segment.get("character_id") or "") != character_id:
                    continue
                try:
                    start = float(segment.get("start_seconds"))
                    end = float(segment.get("end_seconds") or (start + float(segment.get("estimated_duration_seconds") or 0)))
                except (TypeError, ValueError):
                    continue
                local_start = max(0.0, start - elapsed)
                local_end = min(duration, end - elapsed)
                if local_end <= local_start:
                    continue
                span = local_end - local_start
                half_state = "half" if "half" in states else "open"
                events.append({"time": round(local_start, 4), "state": half_state})
                if span > 0.16:
                    events.append({"time": round(local_start + min(0.08, span / 3), 4), "state": "open"})
                    events.append({"time": round(local_end - min(0.08, span / 3), 4), "state": half_state})
                events.append({"time": round(local_end, 4), "state": "closed"})
            if events:
                sprite.setdefault("part_states", {})["mouth"] = sorted(
                    events, key=lambda item: item["time"]
                )
                applied += len(events)
        elapsed += duration
    return applied
