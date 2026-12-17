"""Compile a saved Telegram production checkpoint into the animation-plan contract.

This adapter authors scene semantics and character identity references only. It does
not invent background plates or rig parts, and it never treats flattened scene art
as a background or a puppet. Those assets remain explicit render prerequisites.
"""
from __future__ import annotations

import re
from typing import Any

from services.animation_pipeline import AnimationPlanError, validate_animation_project


class TelegramAnimationCompileError(ValueError):
    """Raised when a saved Telegram project cannot safely become an animation plan."""


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _character_description(character: dict[str, Any]) -> str:
    fields = (
        ("face and hair", "face_and_hair"),
        ("body and posture", "body_and_posture"),
        ("fixed costume", "fixed_costume"),
        ("distinctive details", "distinctive_details"),
    )
    parts = [f"{label}: {_text(character.get(key))}" for label, key in fields if _text(character.get(key))]
    if not parts:
        parts = [_text(character.get("description"))]
    return "; ".join(part for part in parts if part)


def _scene_character_ids(scene: dict[str, Any], characters: dict[str, dict[str, Any]], text: str) -> list[str]:
    explicit = scene.get("character_ids")
    if explicit is None:
        explicit = scene.get("characters")
    if isinstance(explicit, list):
        ids = []
        for item in explicit:
            value = _text(item.get("id") if isinstance(item, dict) else item)
            if value in characters and value not in ids:
                ids.append(value)
        if ids:
            return ids
    lowered = text.casefold()
    found = []
    for character_id, character in characters.items():
        name = _text(character.get("name"))
        if (character_id.casefold() in lowered or
                (len(name) > 1 and re.search(r"(?<![A-Za-z0-9_])" + re.escape(name.casefold()) + r"(?![A-Za-z0-9_])", lowered))):
            found.append(character_id)
    return found


def _duration(scene: dict[str, Any]) -> int:
    raw = scene.get("duration_seconds")
    if raw is None and scene.get("start_seconds") is not None and scene.get("end_seconds") is not None:
        raw = float(scene["end_seconds"]) - float(scene["start_seconds"])
    try:
        value = float(raw if raw is not None else 6)
    except (TypeError, ValueError) as exc:
        raise TelegramAnimationCompileError("Scene duration must be numeric.") from exc
    if value <= 0:
        raise TelegramAnimationCompileError("Scene duration must be positive.")
    # The current prompt provider accepts 4/6/8 second clips. Keep the nearest
    # supported duration and retain the original timing in source_timing below.
    return min((4, 6, 8), key=lambda option: (abs(option - value), option))


def compile_telegram_project_animation_plan(
    project: dict[str, Any],
    *,
    character_reference_paths: dict[str, list[str]],
    aspect_ratio: str = "9:16",
) -> dict[str, Any]:
    """Compile saved project.production checkpoints into a validated scene plan.

    character_reference_paths maps each Character Bible ID to local, already
    downloaded canonical reference-image paths. Scene backgrounds and separated
    transparent rig manifests are intentionally not fabricated by this adapter.
    """
    if not isinstance(project, dict):
        raise TelegramAnimationCompileError("Saved Telegram project must be an object.")
    production = project.get("production")
    if not isinstance(production, dict):
        raise TelegramAnimationCompileError("Saved Telegram project has no production checkpoint.")
    bible = production.get("character_bible")
    bible_characters = bible.get("characters") if isinstance(bible, dict) else None
    environment_only = (
        isinstance(bible, dict)
        and isinstance(bible_characters, list)
        and not bible_characters
        and production.get("image_generation_mode") == "background_only"
    )
    if not isinstance(bible_characters, list) or (not bible_characters and not environment_only):
        raise TelegramAnimationCompileError("Approved Character Bible is missing or has no declared background-only mode.")
    if not isinstance(character_reference_paths, dict):
        raise TelegramAnimationCompileError("Canonical character reference paths must be a dictionary.")
    if bible_characters and not character_reference_paths:
        raise TelegramAnimationCompileError("Canonical character reference image paths are required.")

    characters: dict[str, dict[str, Any]] = {}
    for item in bible_characters:
        if not isinstance(item, dict):
            continue
        character_id = _text(item.get("id"))
        description = _character_description(item)
        references = character_reference_paths.get(character_id)
        if not character_id or not description:
            raise TelegramAnimationCompileError("Every Character Bible entry needs an ID and visual identity.")
        if not isinstance(references, list) or not references or any(not _text(path) for path in references):
            raise TelegramAnimationCompileError(
                f"Canonical reference image paths are missing for character {character_id}."
            )
        characters[character_id] = {
            "name": _text(item.get("name")),
            "description": description,
            "reference_images": list(dict.fromkeys(references))[:3],
            "continuity_notes": "Preserve canonical face, hair, body proportions, fixed costume and palette.",
        }
    if bible_characters and not characters:
        raise TelegramAnimationCompileError("Character Bible contains no usable character entries.")
    project_era = _text(project.get("era")) or _text(bible.get("era"))
    project_region = _text(project.get("region")) or _text(bible.get("region"))
    project_culture = _text(project.get("culture")) or _text(bible.get("culture"))
    project_architecture = _text(project.get("architecture_style")) or _text(bible.get("architecture_style"))
    project_genre = _text(project.get("genre")) or _text(project.get("story_type")) or _text(bible.get("genre")) or "general"
    project_world_theme = _text(project.get("world_theme")) or _text(bible.get("world_theme"))
    raw_locations = bible.get("locations", [])
    if not isinstance(raw_locations, list):
        raise TelegramAnimationCompileError("Character Bible locations must be a list.")
    locations = {}
    for location in raw_locations:
        if not isinstance(location, dict):
            continue
        location_id = _text(location.get("id"))
        location_name = _text(location.get("name"))
        if location_id:
            locations[location_id.casefold()] = location
        if location_name:
            locations[location_name.casefold()] = location

    saved_scenes = production.get("scenes")
    if not isinstance(saved_scenes, list) or not saved_scenes:
        raise TelegramAnimationCompileError("Saved scene prompt checkpoints are missing.")
    scenes = []
    source_timing = []
    for index, source in enumerate(saved_scenes, start=1):
        if not isinstance(source, dict):
            raise TelegramAnimationCompileError(f"Saved scene {index} is not an object.")
        scene_number = source.get("scene", index)
        scene_id = f"scene_{int(scene_number):03d}" if str(scene_number).isdigit() else f"scene_{index:03d}"
        visual = _text(source.get("visual_description")) or _text(source.get("image_prompt"))
        narration = _text(source.get("narration_beat")) or _text(source.get("narration_text"))
        if not visual:
            raise TelegramAnimationCompileError(f"{scene_id} has no approved visual prompt.")
        if not narration:
            narration = visual
        prompt_text = " ".join((visual, narration))
        action = _text(source.get("action"))
        if not action:
            lowered = prompt_text.casefold()
            # Infer only actions explicitly signalled by the approved scene text.
            if any(token in lowered for token in ("walk", "walking", "journey on foot", "step forward", "चालत", "चालतो", "चालते", "निघाला", "निघाली", "प्रवास", "यात्रा", "पायी", "पैदल", "प्रस्थान", "चलता")):
                action = "walk"
            elif any(token in lowered for token in ("run", "running", "दौड़", "धावत", "पळत", "भागता")):
                action = "run"
            elif any(token in lowered for token in ("speaks", "speaking", "says", "said", "dialogue", "बोलतो", "बोलते", "बोलला", "बोलली", "संवाद", "कहा", "बोला", "म्हणाला")):
                action = "speak"
            elif any(token in lowered for token in ("sits", "sitting", "बसतो", "बसते", "बसला", "बसली", "बैठा", "बैठता")):
                action = "sit"
            elif any(token in lowered for token in ("meditates", "meditation", "ध्यान", "तपस्या", "समाधी")):
                action = "meditate"
            elif any(token in lowered for token in ("open", "opens", "opening", "unlock", "unlocks", "उघडतो", "उघडते", "उघडला", "उघडली", "कुलूप उघड", "pick up", "picks up", "उचलतो", "उचलते", "उचलला", "हात पुढे", "स्पर्श कर")):
                action = "reach"
            elif any(token in lowered for token in ("search", "searching", "inspect", "inspects", "examine", "examines", "शोधतो", "शोधते", "तपासतो", "तपासते", "निरीक्षण")):
                action = "look"
            elif any(token in lowered for token in ("read", "reading", "वाचतो", "वाचते", "वाचत", "पढ़ता", "पढ़ती")):
                action = "look"
            elif any(token in lowered for token in ("looks", "looking", "पाहतो", "पाहते", "बघतो", "बघते", "देखता", "नजर")):
                action = "look"
            else:
                action = "idle"
        emotion = _text(source.get("emotion"))
        if not emotion:
            lowered = prompt_text.casefold()
            if any(token in lowered for token in ("afraid", "fear", "scared", "घाबर", "भय", "भीती", "डर")):
                emotion = "fear"
            elif any(token in lowered for token in ("sad", "cry", "दुःख", "रड", "आंसू", "अश्रू")):
                emotion = "sad"
            elif any(token in lowered for token in ("happy", "joy", "smile", "हस", "आनंद", "खुश", "मुस्कुर")):
                emotion = "happy"
            elif any(token in lowered for token in ("angry", "anger", "राग", "क्रोध", "गुस्सा")):
                emotion = "angry"
            elif any(token in lowered for token in ("surprised", "shock", "आश्चर्य", "चकित", "हैरान")):
                emotion = "surprised"
            else:
                emotion = "neutral"
        duration = _duration(source)
        camera_source = _text(source.get("camera"))
        shot_type = ("wide", "medium", "close_up")[(index - 1) % 3]
        if camera_source:
            camera = camera_source
        else:
            camera = {
                "wide": "slow pull-out with gentle parallax, establishing shot",
                "medium": "slow pan " + ("left" if (index // 3) % 2 == 0 else "right") + " with subtle parallax, medium shot",
                "close_up": "slow push-in with gentle parallax, expressive close-up",
            }[shot_type]
        ids = _scene_character_ids(source, characters, prompt_text)
        raw_dialogues = source.get("dialogues") or []
        if not isinstance(raw_dialogues, list):
            raise TelegramAnimationCompileError(f"{scene_id} dialogues must be a list.")
        dialogue_lines = []
        for line_index, line in enumerate(raw_dialogues, 1):
            if not isinstance(line, dict):
                raise TelegramAnimationCompileError(f"{scene_id} dialogue {line_index} must be an object.")
            speaker_id = _text(line.get("speaker_id"))
            spoken_text = _text(line.get("text"))
            if not speaker_id or speaker_id not in characters:
                raise TelegramAnimationCompileError(
                    f"{scene_id} dialogue {line_index} references an unknown Character Bible speaker_id: {speaker_id or '(missing)'}."
                )
            if not spoken_text:
                raise TelegramAnimationCompileError(f"{scene_id} dialogue {line_index} has no text.")
            if speaker_id not in ids:
                ids.append(speaker_id)
            dialogue_lines.append({
                "speaker_id": speaker_id,
                "speaker_name": _text(line.get("speaker_name")) or characters[speaker_id]["name"] or speaker_id,
                "text": spoken_text,
                "emotion": _text(line.get("emotion")) or "neutral",
                "delivery": _text(line.get("delivery")),
                "lip_sync_required": line.get("lip_sync_required") is not False,
            })
        primary_dialogue = dialogue_lines[0] if dialogue_lines else {}
        location_ref = _text(source.get("location_id")) or _text(source.get("location"))
        location = locations.get(location_ref.casefold(), {}) if location_ref else {}
        location_id = _text(location.get("id")) or location_ref
        location_name = _text(location.get("name")) or location_ref
        environment_lock = _text(location.get("fixed_visual_details")) or _text(source.get("environment_lock"))
        era = _text(source.get("era")) or _text(location.get("era")) or project_era
        region = _text(source.get("region")) or _text(location.get("region")) or project_region
        culture = _text(source.get("culture")) or _text(location.get("culture")) or project_culture
        architecture_style = (
            _text(source.get("architecture_style"))
            or _text(location.get("architecture_style"))
            or project_architecture
        )
        recurring_objects = (
            source.get("recurring_objects")
            or location.get("recurring_objects")
            or bible.get("recurring_objects")
            or []
        )
        if isinstance(recurring_objects, str):
            recurring_objects = [recurring_objects] if recurring_objects.strip() else []
        if not isinstance(recurring_objects, list):
            raise TelegramAnimationCompileError(f"{scene_id} recurring_objects must be a list or text.")
        recurring_objects = [_text(item) for item in recurring_objects if _text(item)]
        world_facts = [
            f"Genre: {project_genre}",
            f"Era: {era}" if era else "",
            f"Region: {region}" if region else "",
            f"Culture: {culture}" if culture else "",
            f"Architecture: {architecture_style}" if architecture_style else "",
            f"Location: {location_name}" if location_name else "",
            f"Fixed environment: {environment_lock}" if environment_lock else "",
            "Recurring object continuity: " + "; ".join(recurring_objects) if recurring_objects else "",
            "World accuracy: do not substitute architecture, clothing, artifacts or geography from another culture or period.",
        ]
        world_context = "; ".join(item for item in world_facts if item)
        scenes.append({
            "id": scene_id,
            "duration_seconds": duration,
            "narration": narration,
            "dialogue": primary_dialogue.get("text") or narration,
            "speaker_id": primary_dialogue.get("speaker_id", ""),
            "speaker_name": primary_dialogue.get("speaker_name", ""),
            "dialogues": dialogue_lines,
            "subtitle": True,
            "visual_description": visual,
            "background_description": " ".join(filter(None, (
                _text(project.get("title")), _text(project.get("story_title")),
                world_context, location_name, environment_lock, visual, narration,
            ))),
            "location_id": location_id,
            "location_name": location_name,
            "environment_lock": environment_lock,
            "era": era,
            "region": region,
            "culture": culture,
            "architecture_style": architecture_style,
            "recurring_objects": recurring_objects,
            "world_theme": (
                _text(source.get("world_theme")) or _text(location.get("world_theme"))
                or project_world_theme
                or ("historical_ancient" if any(token in " ".join((world_context, _text(project.get("title")), _text(project.get("story_title")), visual)).casefold() for token in ("takshashila", "taxila", "gurukul", "ancient india", "तक्षशिला", "गुरुकुल", "प्राचीन भारत", "मध्य भारत", "मध्य प्रदेश", "भारतीय मंदिर", "१७ व्या शतकातील", "१७व्या शतकातील", "central india", "madhya pradesh", "indian temple"))
                    else ("dark_horror" if any(token in " ".join((_text(project.get("title")), _text(project.get("story_title")), visual, narration)).casefold() for token in ("horror", "haunted", "ghost", "भयकथा", "भूत", "स्मशान", "हवेली", "भुताटकी"))
                    else "modern_urban"))
            ),
            "shot_type": shot_type,
            "action": action,
            "emotion": emotion,
            "camera": camera,
            "character_ids": ids,
            "transition_in": _text(source.get("transition_in")) or "crossfade",
            "continuity_notes": _text(source.get("continuity_notes")),
        })
        source_timing.append({
            "scene_id": scene_id,
            "source_start_seconds": source.get("start_seconds"),
            "source_end_seconds": source.get("end_seconds"),
            "source_duration_seconds": source.get("duration_seconds"),
            "compiled_clip_seconds": scenes[-1]["duration_seconds"],
        })

    style = _text(bible.get("visual_style")) if isinstance(bible, dict) else ""
    plan = {
        "title": _text(project.get("title")) or _text(project.get("story_title")) or "UNTRACED episode",
        "story_title": _text(project.get("story_title")) or _text(project.get("title")),
        "era": project_era or ("ancient_india" if any(token in " ".join((_text(project.get("title")), _text(project.get("story_title")))).casefold() for token in ("takshashila", "taxila", "gurukul", "ancient india", "तक्षशिला", "गुरुकुल", "प्राचीन भारत", "मध्य भारत", "मध्य प्रदेश", "भारतीय मंदिर", "१७ व्या शतकातील", "१७व्या शतकातील", "central india", "madhya pradesh", "indian temple")) else ""),
        "world_theme": project_world_theme or ("historical_ancient" if any(token in " ".join((_text(project.get("title")), _text(project.get("story_title")))).casefold() for token in ("takshashila", "taxila", "gurukul", "ancient india", "तक्षशिला", "गुरुकुल", "प्राचीन भारत", "मध्य भारत", "मध्य प्रदेश", "भारतीय मंदिर", "१७ व्या शतकातील", "१७व्या शतकातील", "central india", "madhya pradesh", "indian temple")) else ("dark_horror" if any(token in " ".join((_text(project.get("title")), _text(project.get("story_title")))).casefold() for token in ("horror", "haunted", "ghost", "भयकथा", "भूत", "स्मशान", "हवेली", "भुताटकी")) else "modern_urban")),
        "genre": project_genre,
        "region": project_region,
        "culture": project_culture,
        "architecture_style": project_architecture,
        "transition": {"type": "crossfade", "duration": 0.30},
        "aspect_ratio": aspect_ratio,
        "style_guide": style or "Consistent cinematic 2D anime; preserve the approved Character Bible.",
        "characters": characters,
        "allow_characterless": environment_only,
        "scenes": scenes,
    }
    try:
        validated = validate_animation_project(plan)
    except AnimationPlanError as exc:
        raise TelegramAnimationCompileError(str(exc)) from exc
    return {
        "animation_project": validated,
        "source_timing": source_timing,
        "render_prerequisites": {
            "scene_backgrounds": "required_per_scene; must be separate background plates, never flattened scene images",
            "character_rigs": ("not_required_for_background_only_environment_animation" if environment_only else "required_for_each_referenced_character; QC-approved transparent separated parts"),
            "slideshow_fallback": False,
        },
    }
