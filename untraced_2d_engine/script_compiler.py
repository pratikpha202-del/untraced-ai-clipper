"""Compile a structured narration/shot plan into a renderer-ready project.

This is a deterministic compiler: it preserves supplied narration and visual
instructions; it does not pretend to invent artwork or AI storyboards.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from untraced_2d_engine.character_separation import (
    CharacterSeparationError, compile_character_scene, normalize_character_registry,
)


class ScriptCompileError(ValueError):
    """Invalid script plan or unsupported scene description."""


def _duration(scene: dict[str, Any], words_per_minute: float) -> float:
    explicit = scene.get("duration")
    narration = scene.get("narration", "")
    if explicit is not None:
        try:
            duration = float(explicit)
        except (TypeError, ValueError) as exc:
            raise ScriptCompileError("scene duration must be numeric") from exc
        if not math.isfinite(duration) or duration <= 0:
            raise ScriptCompileError("scene duration must be greater than zero")
        return duration
    words = len(str(narration).split())
    return max(2.0, words / words_per_minute * 60.0)


def _allocate_scene_durations(scenes: list[dict[str, Any]], wpm: float, target_value: Any, minimum_value: Any = 2.0, maximum_value: Any = 3600.0) -> list[float]:
    """Allocate a requested runtime across auto-timed beats; explicit durations stay fixed."""
    try:
        minimum, maximum = float(minimum_value), float(maximum_value)
        target = None if target_value is None else float(target_value)
    except (TypeError, ValueError) as exc:
        raise ScriptCompileError("target/minimum/maximum scene durations must be numeric") from exc
    if not math.isfinite(minimum) or minimum <= 0 or not math.isfinite(maximum) or maximum < minimum:
        raise ScriptCompileError("scene duration bounds are invalid")
    if target is not None and (not math.isfinite(target) or target <= 0):
        raise ScriptCompileError("target duration must be positive")
    result: list[float | None] = []
    indexes, weights, fixed = [], [], 0.0
    for i, scene in enumerate(scenes):
        if scene.get("duration") is not None:
            value = _duration(scene, wpm); result.append(value); fixed += value
        else:
            result.append(None); indexes.append(i); weights.append(max(1, len(str(scene.get("narration", "")).split())))
    if not indexes:
        if target is not None and not math.isclose(fixed, target, abs_tol=0.05):
            raise ScriptCompileError("target duration conflicts with fully explicit scene durations")
        return [float(x) for x in result]
    budget = target - fixed if target is not None else sum(max(minimum, w / wpm * 60.0) for w in weights)
    if budget < len(indexes) * minimum - 1e-9 or budget > len(indexes) * maximum + 1e-9:
        raise ScriptCompileError("target duration is outside the capacity of the automatic scenes")
    active = list(range(len(indexes))); allocated = [0.0] * len(indexes)
    while active:
        total_weight = sum(weights[i] for i in active); capped = []
        for i in active:
            share = budget * weights[i] / total_weight
            if share < minimum: allocated[i] = minimum; capped.append(i)
            elif share > maximum: allocated[i] = maximum; capped.append(i)
        if not capped:
            for i in active: allocated[i] = budget * weights[i] / total_weight
            break
        for i in capped: budget -= allocated[i]; active.remove(i)
    for i, value in zip(indexes, allocated): result[i] = value
    return [float(x) for x in result]

def compile_script_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Convert narration beats plus authored visual shot specs into engine JSON.

    Input shape:
      {title, fps?, words_per_minute?, characters?, transition?,
       scenes:[{id, narration, duration?, visual:{background?, background_layers?,
       sprites, camera?, effects?}}]}
    """
    if not isinstance(plan, dict):
        raise ScriptCompileError("script plan must be a JSON object")
    title = str(plan.get("title", "")).strip()
    if not title:
        raise ScriptCompileError("script plan requires a title")
    try:
        fps = int(plan.get("fps", 24))
        wpm = float(plan.get("words_per_minute", 145))
    except (TypeError, ValueError) as exc:
        raise ScriptCompileError("fps and words_per_minute must be numeric") from exc
    if not 1 <= fps <= 60:
        raise ScriptCompileError("fps must be between 1 and 60")
    if not math.isfinite(wpm) or not 60 <= wpm <= 240:
        raise ScriptCompileError("words_per_minute must be between 60 and 240")
    source_scenes = plan.get("scenes")
    if not isinstance(source_scenes, list) or not source_scenes:
        raise ScriptCompileError("script plan requires at least one scene")

    character_registry = plan.get("character_registry")
    normalized_registry = None
    if character_registry is not None:
        try:
            normalized_registry = normalize_character_registry(character_registry)
        except CharacterSeparationError as exc:
            raise ScriptCompileError(str(exc)) from exc

    scene_durations = _allocate_scene_durations(source_scenes, wpm, plan.get("target_duration_seconds"), plan.get("min_scene_duration", 2.0), plan.get("max_scene_duration", 3600.0))
    compiled: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(source_scenes, 1):
        if not isinstance(item, dict):
            raise ScriptCompileError(f"scene {index} must be an object")
        scene_id = str(item.get("id") or f"scene-{index:03d}").strip()
        if not scene_id or scene_id in seen:
            raise ScriptCompileError(f"scene {index} has a missing or duplicate id")
        seen.add(scene_id)
        narration = item.get("narration", "")
        if not isinstance(narration, str):
            raise ScriptCompileError(f"scene {scene_id} narration must be text")
        visual = item.get("visual")
        if not isinstance(visual, dict):
            raise ScriptCompileError(f"scene {scene_id} requires a visual object")
        if not visual.get("background") and not visual.get("background_layers"):
            raise ScriptCompileError(f"scene {scene_id} requires a background or background_layers")
        sprites = visual.get("sprites", [])
        if not isinstance(sprites, list):
            raise ScriptCompileError(f"scene {scene_id} sprites must be a list")
        speaker = item.get("speaker", "")
        dialogue = item.get("dialogue", "")
        subtitle = item.get("subtitle", bool(dialogue))
        if not isinstance(speaker, str) or not isinstance(dialogue, str):
            raise ScriptCompileError(f"scene {scene_id} speaker and dialogue must be text")
        if not isinstance(subtitle, bool):
            raise ScriptCompileError(f"scene {scene_id} subtitle must be true or false")
        compiled_scene = {
            "id": scene_id,
            "duration": scene_durations[index - 1],
            "narration": narration,
            "shot_type": str(item.get("shot_type", "unspecified")),
            "story_beat": str(item.get("story_beat", "")),
            "speaker": speaker.strip(),
            "dialogue": dialogue.strip(),
            "subtitle": subtitle,
            # Keep authored acting/wardrobe instructions attached to the scene.
            # The renderer only applies these when matching approved assets/rig
            # variants are supplied; it never recolors or redraws a locked character.
            "acting": item.get("acting", {}),
            "wardrobe": item.get("wardrobe", {}),
            **visual,
        }
        if normalized_registry is not None:
            try:
                compiled_scene = compile_character_scene(compiled_scene, normalized_registry)
            except CharacterSeparationError as exc:
                raise ScriptCompileError(f"scene {scene_id}: {exc}") from exc
        compiled.append(compiled_scene)

    transition = plan.get("transition", {"type": "cut", "duration": 0})
    if not isinstance(transition, dict):
        raise ScriptCompileError("transition must be an object")
    if transition.get("type", "cut") not in ("cut", "crossfade"):
        raise ScriptCompileError("transition type must be cut or crossfade")
    return {
        "title": title,
        "fps": fps,
        "characters": plan.get("characters", {}),
        "character_registry": character_registry or [],
        "scenes": compiled,
        "transition": transition,
        "script_metadata": {
            "compiler": "untraced-script-plan-v4-adaptive-timing",
            "words_per_minute": wpm,
            "narration_preserved": True,
            "scene_count": len(compiled),
            "target_duration_seconds": plan.get("target_duration_seconds"),
            "compiled_duration_seconds": round(sum(scene["duration"] for scene in compiled), 3),
            "adaptive_timing": True,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile a UNTRACED narration and shot plan into renderer JSON")
    parser.add_argument("script_plan", help="Input JSON narration/shot plan")
    parser.add_argument("--output", required=True, help="Output renderer project JSON")
    args = parser.parse_args()
    source = Path(args.script_plan)
    try:
        plan = json.loads(source.read_text(encoding="utf-8"))
        project = compile_script_plan(plan)
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Could not read script plan: {exc}") from exc
    except ScriptCompileError as exc:
        raise SystemExit(f"Invalid script plan: {exc}") from exc
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(project, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "scenes": len(project["scenes"]),
                      "duration_seconds": round(sum(s["duration"] for s in project["scenes"]), 3),
                      "narration_preserved": True}, indent=2))


if __name__ == "__main__":
    main()
