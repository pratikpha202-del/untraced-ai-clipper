"""Story-driven cast discovery and Character Bible seed generation.

Scene and cast counts are derived from the current script, never fixed to a
previous episode's scene total. Dialogue speakers and explicit cast headings
are authoritative; visual mentions map those known identities to scenes.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

_CAST_HEADER = re.compile(r"^(?:cast|characters?|main characters?|पात्र|पात्रे|कलाकार)\s*:\s*(.+)$", re.I)
_NARRATORS = {
    "narrator", "voiceover", "voice over", "vo", "निवेदक", "निवेदन",
    "सूत्रधार", "कथन", "background voice",
}
_SPLIT_CAST = re.compile(r"\s*(?:,|;|\||&|\band\b|\bआणि\b)\s*", re.I)


def _display_name(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip(" \t:;,.|")


def _character_id(name: str, index: int) -> str:
    normalized = unicodedata.normalize("NFKD", name.casefold())
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii")
    slug = "".join(ch if ch.isalnum() else "-" for ch in ascii_name)
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug[:64] or f"character-{index:03d}"


def _is_narrator(name: str) -> bool:
    return _display_name(name).casefold() in _NARRATORS


def _preamble_cast(raw_script: str) -> list[str]:
    names: list[str] = []
    for line in raw_script.splitlines():
        line = line.strip()
        if re.match(r"^scene\s+\d+", line, re.I):
            break
        match = _CAST_HEADER.match(line)
        if match:
            names.extend(_display_name(part) for part in _SPLIT_CAST.split(match.group(1)))
    return names


def derive_story_character_bible(raw_script: str, scenes: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive unique named cast, per-scene appearances and auto-design profiles."""
    if not isinstance(raw_script, str) or not raw_script.strip():
        raise ValueError("story script must be non-empty text")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("parsed scenes are required to derive the story Character Bible")

    names: list[str] = []
    for name in _preamble_cast(raw_script):
        if name and not _is_narrator(name) and name.casefold() not in {n.casefold() for n in names}:
            names.append(name)

    for scene in scenes:
        for dialogue in scene.get("dialogues", []):
            speaker = _display_name(dialogue.get("speaker"))
            if speaker and not _is_narrator(speaker) and speaker.casefold() not in {n.casefold() for n in names}:
                names.append(speaker)

    appearances: dict[str, list[int]] = {name: [] for name in names}
    for scene in scenes:
        scene_number = int(scene.get("scene_number", 0))
        dialogue_names = {
            _display_name(item.get("speaker")).casefold()
            for item in scene.get("dialogues", [])
            if not _is_narrator(item.get("speaker"))
        }
        visual = " ".join([str(scene.get("visual", "")), *(str(item.get("text", "")) for item in scene.get("dialogues", []))]).casefold()
        for name in names:
            if name.casefold() in dialogue_names or name.casefold() in visual:
                appearances[name].append(scene_number)

    characters = []
    for index, name in enumerate(names, 1):
        scene_numbers = appearances[name]
        scene_context = [
            str(scene.get("visual") or scene.get("title") or "").strip()
            for scene in scenes if int(scene.get("scene_number", 0)) in scene_numbers
        ]
        context = "; ".join(dict.fromkeys(part for part in scene_context if part))[:1200]
        profile = {
            "character_id": _character_id(name, index),
            "display_name": name,
            "identity_lock": True,
            "description": (
                f"Create an original, visually distinctive 2D anime character named {name}. "
                f"Story role: {'speaking character' if any(name.casefold() == _display_name(d.get('speaker')).casefold() for s in scenes for d in s.get('dialogues', [])) else 'named supporting character'}. "
                f"Story context: {context or 'The character is part of this story cast.'} "
                "Invent a coherent age-appropriate appearance that fits this story, and establish "
                "one definitive canonical design in this first reference sheet."
            ),
            "visual_design_instruction": (
                f"Design {name} as a distinct individual, not a duplicate of another cast member. "
                "Choose a memorable face, hairstyle, silhouette, outfit and palette suited to the story context. "
                "Once this first model sheet is approved, reuse its exact visual identity in every scene."
            ),
            "story_scene_numbers": scene_numbers,
            "identity_source": "auto_generated_canonical_reference",
            "identity_lock_stage": "lock_after_reference_generation",
        }
        characters.append(profile)

    scene_count = len(scenes)
    return {
        "schema_version": 1,
        "source": "current_story_script",
        "scene_count": scene_count,
        "character_count": len(characters),
        "characters": characters,
        "rules": {
            "fixed_scene_count": False,
            "fixed_character_count": False,
            "scene_count_source": "parsed_script_scenes",
            "character_count_source": "explicit_cast_and_unique_dialogue_speakers",
            "user_reference_image_required": False,
            "generate_one_canonical_reference_per_character": True,
            "reuse_same_character_identity_across_all_scenes": True,
            "preserve_existing_scene_images": True,
            "scene_cast_allowlist_required": True,
            "canonical_reference_is_visual_source_of_truth": True,
            "lock_face_hair_skin_tone_body_proportions_and_base_costume": True,
            "no_character_substitution_or_duplicate_lookalikes": True,
        },
        "limitations": [
            "Non-speaking characters must be named in a Cast:/Characters:/पात्र: header or in structured cast metadata.",
            "A narrator is not counted as an on-screen character unless explicitly listed in the cast.",
        ],
    }
