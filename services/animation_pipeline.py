"""Script-driven animation plan validation and prompt compilation.

This module does not generate video. It turns a reviewed scene plan into
provider-neutral motion prompts while locking recurring character references.
"""
from __future__ import annotations
from typing import Any

class AnimationPlanError(ValueError):
    """Raised when a script-driven animation project is incomplete."""


_ALLOWED_DURATIONS = {4, 6, 8}
_ALLOWED_ASPECTS = {"9:16", "16:9"}


def validate_animation_project(project: dict[str, Any]) -> dict[str, Any]:
    """Validate a complete scene plan and return a normalized copy."""
    if not isinstance(project, dict):
        raise AnimationPlanError("project must be an object")
    title = str(project.get("title", "")).strip()
    if not title:
        raise AnimationPlanError("project.title is required")
    aspect = str(project.get("aspect_ratio", "9:16"))
    if aspect not in _ALLOWED_ASPECTS:
        raise AnimationPlanError("aspect_ratio must be 9:16 or 16:9")

    characters = project.get("characters")
    allow_characterless = project.get("allow_characterless") is True
    if not isinstance(characters, dict) or (not characters and not allow_characterless):
        raise AnimationPlanError("characters must be an object; an empty object is allowed only for explicit environment-only projects")
    normalized_characters: dict[str, dict[str, Any]] = {}
    for character_id, character in characters.items():
        if not isinstance(character_id, str) or not character_id.strip():
            raise AnimationPlanError("character IDs must be non-empty strings")
        if not isinstance(character, dict):
            raise AnimationPlanError(f"character {character_id} must be an object")
        description = str(character.get("description", "")).strip()
        refs = character.get("reference_images")
        if not description:
            raise AnimationPlanError(f"character {character_id} needs a visual description")
        if not isinstance(refs, list) or not refs or any(
            not isinstance(ref, str) or not ref.strip() for ref in refs
        ):
            raise AnimationPlanError(f"character {character_id} needs reference_images")
        normalized_characters[character_id] = {
            "description": description,
            "reference_images": list(refs[:3]),
            "continuity_notes": str(character.get("continuity_notes", "")).strip(),
        }

    scenes = project.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise AnimationPlanError("scenes must contain at least one scene")
    normalized_scenes = []
    seen_scene_ids: set[str] = set()
    for index, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            raise AnimationPlanError(f"scene {index} must be an object")
        scene_id = str(scene.get("id", f"scene_{index:03d}")).strip()
        if not scene_id or scene_id in seen_scene_ids:
            raise AnimationPlanError(f"scene {index} has a missing or duplicate id")
        seen_scene_ids.add(scene_id)
        if project.get("duration_policy") == "owned_renderer":
            try:
                duration = float(scene.get("duration_seconds", 8))
            except (TypeError, ValueError) as exc:
                raise AnimationPlanError(f"{scene_id}.duration_seconds must be numeric") from exc
            if not 0.1 <= duration <= 180 or duration != duration or duration in (float("inf"), float("-inf")):
                raise AnimationPlanError(f"{scene_id}.duration_seconds must be finite and between 0.1 and 180")
            duration = round(duration, 3)
        else:
            try:
                duration = int(scene.get("duration_seconds", 8))
            except (TypeError, ValueError) as exc:
                raise AnimationPlanError(f"{scene_id}.duration_seconds must be an integer") from exc
            if duration not in _ALLOWED_DURATIONS:
                raise AnimationPlanError(f"{scene_id}.duration_seconds must be 4, 6, or 8")
        required = ("narration", "visual_description", "action", "emotion", "camera")
        values = {key: str(scene.get(key, "")).strip() for key in required}
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise AnimationPlanError(f"{scene_id} missing: {', '.join(missing)}")
        transition_in = str(scene.get("transition_in", "match_action")).strip()
        if transition_in not in {"match_action", "cut", "crossfade"}:
            raise AnimationPlanError(f"{scene_id}.transition_in must be match_action, cut or crossfade")
        transition_duration = scene.get("transition_duration_seconds")
        if transition_duration is not None:
            try:
                transition_duration = float(transition_duration)
            except (TypeError, ValueError) as exc:
                raise AnimationPlanError(f"{scene_id}.transition_duration_seconds must be numeric") from exc
            if transition_duration < 0 or transition_duration > 2:
                raise AnimationPlanError(f"{scene_id}.transition_duration_seconds must be between 0 and 2")
        character_ids = scene.get("character_ids", [])
        if not isinstance(character_ids, list):
            raise AnimationPlanError(f"{scene_id}.character_ids must be a list")
        dialogue_lines = scene.get("dialogues", [])
        if not isinstance(dialogue_lines, list):
            raise AnimationPlanError(f"{scene_id}.dialogues must be a list")
        normalized_dialogues = []
        for line_index, line in enumerate(dialogue_lines, 1):
            if not isinstance(line, dict):
                raise AnimationPlanError(f"{scene_id}.dialogues[{line_index}] must be an object")
            speaker_id = str(line.get("speaker_id", "")).strip()
            spoken_text = str(line.get("text", "")).strip()
            if not speaker_id or speaker_id not in normalized_characters:
                raise AnimationPlanError(f"{scene_id}.dialogues[{line_index}] references an unknown speaker_id")
            if not spoken_text:
                raise AnimationPlanError(f"{scene_id}.dialogues[{line_index}] text must not be empty")
            if speaker_id not in character_ids:
                character_ids.append(speaker_id)
            normalized_dialogues.append({
                "speaker_id": speaker_id,
                "speaker_name": str(line.get("speaker_name", speaker_id)).strip() or speaker_id,
                "text": spoken_text,
                "emotion": str(line.get("emotion", "neutral")).strip() or "neutral",
                "delivery": str(line.get("delivery", "")).strip(),
                "lip_sync_required": line.get("lip_sync_required") is not False,
            })
        unknown = sorted(set(character_ids) - set(normalized_characters))
        if unknown:
            raise AnimationPlanError(f"{scene_id} references unknown characters: {', '.join(unknown)}")
        primary_dialogue = normalized_dialogues[0] if normalized_dialogues else {}
        normalized_scenes.append({
            "id": scene_id, "duration_seconds": duration, **values,
            "character_ids": list(dict.fromkeys(character_ids)),
            "speaker_id": str(scene.get("speaker_id") or primary_dialogue.get("speaker_id") or "").strip(),
            "dialogues": normalized_dialogues,
            "transition_in": transition_in,
            "transition_duration_seconds": transition_duration,
            "continuity_notes": str(scene.get("continuity_notes", "")).strip(),
            "dialogue": str(scene.get("dialogue", "")).strip(),
            "subtitle": bool(scene.get("subtitle", True)),
            "speaker": str(scene.get("speaker") or primary_dialogue.get("speaker_name") or "").strip(),
            "world_theme": str(scene.get("world_theme", "")).strip(),
            "background_description": str(scene.get("background_description", "")).strip(),
            "location_id": str(scene.get("location_id", "")).strip(),
            "location_name": str(scene.get("location_name", "")).strip(),
            "environment_lock": str(scene.get("environment_lock", "")).strip(),
            "shot_type": str(scene.get("shot_type", "")).strip(),
            "era": str(scene.get("era", "")).strip(),
            "region": str(scene.get("region", "")).strip(),
            "culture": str(scene.get("culture", "")).strip(),
            "architecture_style": str(scene.get("architecture_style", "")).strip(),
            "location": str(scene.get("location", "")).strip(),
            "recurring_objects": scene.get("recurring_objects") or [],
        })
    return {
        "title": title, "aspect_ratio": aspect,
        "duration_policy": str(project.get("duration_policy", "provider_clip")),
        "style_guide": str(project.get("style_guide", "")).strip(),
        "story_title": str(project.get("story_title", "")).strip(),
        "era": str(project.get("era", "")).strip(),
        "world_theme": str(project.get("world_theme", "")).strip(),
        "genre": str(project.get("genre", project.get("story_type", project.get("theme", "general")))).strip(),
        "region": str(project.get("region", "")).strip(),
        "location": str(project.get("location", "")).strip(),
        "culture": str(project.get("culture", "")).strip(),
        "architecture_style": str(project.get("architecture_style", "")).strip(),
        "recurring_objects": project.get("recurring_objects") or [],
        "characters": normalized_characters, "scenes": normalized_scenes,
        "allow_characterless": allow_characterless,
    }


def compile_scene_prompt(project: dict[str, Any], scene: dict[str, Any]) -> str:
    """Compile one prompt with explicit character identity locks."""
    checked = validate_animation_project(project)
    scene_id = str(scene.get("id", ""))
    match = next((item for item in checked["scenes"] if item["id"] == scene_id), None)
    if match is None:
        raise AnimationPlanError(f"unknown scene id: {scene_id}")
    character_blocks = []
    for character_id in match["character_ids"]:
        character = checked["characters"][character_id]
        block = f"CHARACTER IDENTITY LOCK — {character_id}: {character['description']}. "
        if character["continuity_notes"]:
            block += f"Continuity: {character['continuity_notes']}. "
        character_blocks.append(block)
    from services.story_visual_profiles import build_visual_context
    world = build_visual_context(checked, match)
    world_facts = []
    for label, key in (("Historical era", "era"), ("Geographic region", "region"),
                       ("Exact location", "location"), ("Cultural context", "culture"),
                       ("Architecture", "architecture"), ("Environment", "environment"),
                       ("Locked environment continuity", "environment_lock"),
                       ("Recurring object continuity", "recurring_objects")):
        if world[key]:
            world_facts.append(f"{label}: {world[key]}.")
    parts = [
        f"Create a polished 2D anime-style animated shot for '{checked['title']}'.",
        f"Aspect ratio {checked['aspect_ratio']}; duration {match['duration_seconds']} seconds.",
        f"Genre-specific visual treatment ({world['genre']}): {world['art_direction']}.",
        f"Art direction: {checked['style_guide'] or 'consistent cinematic 2D anime illustration, clean linework and expressive acting'}.",
        *world_facts,
        "WORLD ACCURACY LOCK: depict only the period, geography, culture and architecture stated above. "
        "Never substitute Japanese, Chinese, Egyptian, European or other architectural motifs unless the "
        "script explicitly establishes that place or influence. If a fact is not supplied, do not invent a "
        "specific historical culture or landmark; use a neutral setting consistent with the scene.",
        *character_blocks,
        f"Visual scene: {match['visual_description']}.",
        f"Background and set dressing: {world['environment'] or match['visual_description']}.",
        (
            f"Environment and subject motion: {match['action']}."
            if checked["allow_characterless"] else f"Character action and physical motion: {match['action']}."
        ),
        *([] if checked["allow_characterless"] else [f"Emotional acting: {match['emotion']}."]),
        f"Camera and composition: {match['camera']}.",
        f"Story/dialogue context (do not render as on-screen text): {match['narration']}.",
        f"Transition continuity: {match['transition_in']}.",
        f"Scene continuity: {match['continuity_notes']}.",
        (
            "Animate the environment and described non-character subjects with visible, scene-specific motion, "
            "layered depth/parallax, coherent lighting and stable architecture. Do not invent people, silhouettes "
            "or character overlays. No captions, logos or watermarks."
            if checked["allow_characterless"] else
            "Keep face, hairstyle, clothing, proportions and palette consistent with supplied references. "
            "Animate the described action with natural in-between motion, secondary hair/clothing "
            "movement, coherent lighting and stable anatomy. No captions, logos or watermarks."
        ),
    ]
    return "\n".join(part for part in parts if part)


def compile_animation_prompts(project: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate the project and compile provider-neutral prompts in scene order."""
    checked = validate_animation_project(project)
    return [{
        "scene_id": scene["id"],
        "duration_seconds": scene["duration_seconds"],
        "aspect_ratio": checked["aspect_ratio"],
        # Keep each character's identity references grouped. Veo's subject-reference
        # endpoint accepts up to three images for ONE subject, not mixed characters.
        "character_references": {
            character_id: list(checked["characters"][character_id]["reference_images"])
            for character_id in scene["character_ids"]
        },
        # Convenience for single-character shots only; never flatten multiple identities.
        "reference_images": (
            list(checked["characters"][scene["character_ids"][0]]["reference_images"])
            if len(scene["character_ids"]) == 1 else []
        ),
        "prompt": compile_scene_prompt(checked, scene),
    } for scene in checked["scenes"]]
