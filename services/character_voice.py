"""Character-aware, source-preserving speech request compiler.

This module prepares provider-neutral TTS requests. It does not synthesize audio.
"""
from __future__ import annotations

from typing import Any
from services.scene_performance import compile_scene_performance, PerformancePlanError

LANGUAGE_ALIASES = {
    "marathi": "mr", "mr-in": "mr", "hindi": "hi", "hi-in": "hi",
    "english": "en", "en-in": "en", "en-us": "en",
}
LANGUAGE_CODES = {"mr", "hi", "en"}


class VoiceRequestError(ValueError):
    """Raised when a character speech request cannot be compiled."""


def normalize_language(language: str) -> str:
    if not isinstance(language, str) or not language.strip():
        raise VoiceRequestError("language is required")
    raw = language.strip().lower().replace("_", "-")
    code = LANGUAGE_ALIASES.get(raw, raw.split("-")[0])
    if code not in LANGUAGE_CODES:
        raise VoiceRequestError(f"unsupported language: {language}")
    return code


def split_text_preserving_source(text: str, max_chars: int = 2600) -> list[dict[str, Any]]:
    """Split into contiguous chunks; concatenating chunk text reproduces input exactly."""
    if not isinstance(text, str) or not text:
        raise VoiceRequestError("dialogue text cannot be empty")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise VoiceRequestError("max_chars must be a positive integer")

    chunks: list[dict[str, Any]] = []
    start = 0
    while start < len(text):
        limit = min(start + max_chars, len(text))
        end = limit
        if limit < len(text):
            # Prefer a natural boundary, but never trim or skip the separator.
            floor = start + max(1, max_chars // 2)
            candidates = [
                text.rfind("\n", floor, limit),
                text.rfind(" ", floor, limit),
                text.rfind("\t", floor, limit),
            ]
            boundary = max(candidates)
            if boundary >= floor:
                end = boundary + 1
        if end <= start:
            end = limit
        chunks.append({"text": text[start:end], "start": start, "end": end})
        start = end
    if "".join(item["text"] for item in chunks) != text:
        raise VoiceRequestError("internal chunking error: source text was not preserved")
    return chunks


def compile_character_voice_requests(
    project: dict[str, Any],
    scene_id: str,
    language: str,
    provider: str = "gemini",
    max_chars: int = 2600,
) -> list[dict[str, Any]]:
    """Compile one provider-neutral TTS request per dialogue chunk."""
    lang = normalize_language(language)
    if not isinstance(provider, str) or not provider.strip():
        raise VoiceRequestError("provider name is required")
    try:
        scene = compile_scene_performance(project, scene_id)
    except PerformancePlanError:
        raise

    requests: list[dict[str, Any]] = []
    for cue_index, cue in enumerate(scene["voice_cues"]):
        source_text = cue.get("text", "")
        if not source_text:
            continue
        speaker = cue.get("speaker_id")
        if not speaker:
            raise VoiceRequestError(f"dialogue cue {cue_index} has no speaker_id")
        profile = project["characters"][speaker]
        supported = {normalize_language(item) for item in profile.get("languages", ["mr"])}
        if lang not in supported:
            raise VoiceRequestError(f"character {speaker} has no configured voice for language {lang}")
        source_start = cue.get("script_start")
        source_end = cue.get("script_end")
        if not isinstance(source_start, int) or not isinstance(source_end, int):
            raise VoiceRequestError(f"dialogue cue {cue_index} is missing validated source offsets")
        if source_end - source_start != len(source_text):
            raise VoiceRequestError(f"dialogue cue {cue_index} source offsets do not match text length")

        for chunk_index, chunk in enumerate(split_text_preserving_source(source_text, max_chars)):
            requests.append({
                "provider": provider.strip().lower(),
                "character_id": speaker,
                "voice_id": str(profile["voice_id"]),
                "language": lang,
                "text": chunk["text"],
                "source_script_start": source_start + chunk["start"],
                "source_script_end": source_start + chunk["end"],
                "scene_id": scene_id,
                "cue_index": cue_index,
                "chunk_index": chunk_index,
                "emotion": cue["emotion"],
                "intensity": cue["intensity"],
                "delivery": cue.get("delivery", "natural"),
                "voice_direction": dict(cue["voice_direction"]),
                "start_seconds": cue["start_seconds"],
                "end_seconds": cue["end_seconds"],
            })
    return requests
