"""Reusable narration-to-scene timing reconciliation for UNTRACED stories."""
from __future__ import annotations

import math
import re
from typing import Any

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


class StorySceneTimingError(ValueError):
    """Raised when scene timing cannot be reconciled safely."""


def _spoken_words(scene: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key in ("narration", "narration_beat", "narration_text", "dialogue", "dialogue_text"):
        value = scene.get(key)
        if isinstance(value, str) and value.strip() and value.strip() not in values:
            values.append(value.strip())
    dialogues = scene.get("dialogues")
    if isinstance(dialogues, list):
        for item in dialogues:
            if isinstance(item, dict):
                value = item.get("text")
                if isinstance(value, str) and value.strip() and value.strip() not in values:
                    values.append(value.strip())
    return values


def reconcile_scene_durations(
    scenes: list[dict[str, Any]],
    audio_duration: float,
    *,
    tolerance_seconds: float = 0.04,
    minimum_scene_seconds: float = 1.25,
) -> dict[str, Any]:
    """Distribute the real mixed-audio duration across every scene, never only the last.

    Exact saved scene timings are retained when they already cover the audio.
    Otherwise each scene receives a share weighted by its spoken narration/dialogue
    word count. This prevents a missing timing checkpoint from turning the final
    scene into a long frozen hold while preserving the complete audio.
    """
    if not isinstance(scenes, list) or not scenes:
        raise StorySceneTimingError("At least one authored scene is required for timing reconciliation.")
    try:
        total_audio = float(audio_duration)
    except (TypeError, ValueError) as exc:
        raise StorySceneTimingError("Audio duration must be numeric.") from exc
    if not math.isfinite(total_audio) or total_audio <= 0:
        raise StorySceneTimingError("Audio duration must be finite and positive.")
    if not math.isfinite(float(tolerance_seconds)) or tolerance_seconds < 0:
        raise StorySceneTimingError("Timing tolerance must be finite and non-negative.")
    try:
        minimum = float(minimum_scene_seconds)
    except (TypeError, ValueError) as exc:
        raise StorySceneTimingError("Minimum scene duration must be numeric.") from exc
    if not math.isfinite(minimum) or minimum <= 0:
        raise StorySceneTimingError("Minimum scene duration must be finite and positive.")
    max_scene_seconds = 12.0
    effective_cap = max(max_scene_seconds, total_audio / len(scenes))

    current: list[float] = []
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            raise StorySceneTimingError(f"Scene {index} must be an object.")
        try:
            value = float(scene.get("duration", scene.get("duration_seconds", 0)) or 0)
        except (TypeError, ValueError) as exc:
            raise StorySceneTimingError(f"Scene {index} duration must be numeric.") from exc
        if not math.isfinite(value) or value <= 0:
            raise StorySceneTimingError(f"Scene {index} duration must be finite and positive.")
        current.append(value)

    current_total = sum(current)
    if abs(current_total - total_audio) <= tolerance_seconds:
        return {
            "status": "already_aligned",
            "strategy": "preserved_saved_scene_timing",
            "scene_count": len(scenes),
            "audio_duration_seconds": round(total_audio, 3),
            "visual_duration_seconds": round(current_total, 3),
            "max_scene_seconds": round(max(current), 3),
            "long_scene_count": sum(value > 12.0 for value in current),
        }

    weights = []
    for scene, old_duration in zip(scenes, current):
        spoken = " ".join(_spoken_words(scene))
        count = len(_WORD.findall(spoken))
        weights.append(float(count) if count else max(1.0, old_duration))
    weight_total = sum(weights)
    floor = min(minimum, total_audio / len(scenes) * 0.5)
    durations = [floor] * len(scenes)
    active = list(range(len(scenes)))
    remaining = max(0.0, total_audio - floor * len(scenes))
    # Water-fill long narration beats up to a 12-second shot, then redistribute
    # their remaining time to the other scenes. If the episode itself is longer
    # than the total cap, the cap rises to the episode average rather than losing audio.
    while active and remaining > 0.0001:
        active_weight = sum(weights[index] for index in active)
        capped = [
            index for index in active
            if durations[index] + remaining * weights[index] / active_weight > effective_cap
        ]
        if not capped:
            for index in active:
                durations[index] += remaining * weights[index] / active_weight
            remaining = 0.0
            break
        for index in capped:
            allocation = effective_cap - durations[index]
            durations[index] = effective_cap
            remaining -= allocation
            active.remove(index)

    # Millisecond precision, with only the rounding remainder applied to the
    # final entry. The remainder is sub-millisecond, never a dialogue-tail hold.
    rounded = [round(value, 3) for value in durations]
    rounded[-1] = round(total_audio - sum(rounded[:-1]), 3)
    if rounded[-1] <= 0:
        raise StorySceneTimingError("Timing reconciliation produced a non-positive final scene.")

    for scene, value in zip(scenes, rounded):
        scene["duration"] = value
        if "duration_seconds" in scene:
            scene["duration_seconds"] = value

    return {
        "status": "reconciled",
        "strategy": "spoken_word_weighted_distribution",
        "scene_count": len(scenes),
        "audio_duration_seconds": round(total_audio, 3),
        "previous_visual_duration_seconds": round(current_total, 3),
        "visual_duration_seconds": round(sum(rounded), 3),
        "min_scene_seconds": round(min(rounded), 3),
        "max_scene_seconds": round(max(rounded), 3),
        "long_scene_count": sum(value > 12.0 for value in rounded),
    }
