"""Opt-in, transcript-grounded MFA alignment for owned 2D dialogue renders.

No transcript or phoneme timing is guessed. Alignment runs only when the project
explicitly enables it and compatible local MFA models are configured.
"""
from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path
from typing import Any, Callable

from services.forced_alignment import ForcedAlignmentError, MontrealForcedAligner


class AutomaticLipSyncError(RuntimeError):
    """Configured phoneme alignment could not be completed safely."""


def _audio_duration(path: Path, ffprobe: str = "ffprobe") -> float:
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError) as exc:
        raise AutomaticLipSyncError("ffprobe returned no valid narration duration.") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise AutomaticLipSyncError("Narration duration must be finite and positive.")
    return duration


def select_amplitude_lipsync_target(
    animation_project: dict[str, Any],
    voice: dict[str, Any] | None = None,
) -> dict[str, str] | None:
    """Choose a safe single speaker for narration-envelope lip-sync.

    A mixed narration track has no per-speaker timing. Therefore it may drive
    one explicitly selected speaker, or the only eligible mouth rig in the
    project. With multiple eligible characters and no speaker selection, do
    not animate an arbitrary first character.
    """
    characters = animation_project.get("characters")
    if not isinstance(characters, dict):
        return None
    eligible: list[dict[str, str]] = []
    for character_id, definition in characters.items():
        rig = definition.get("rig") if isinstance(definition, dict) else None
        if not isinstance(rig, list):
            continue
        mouth = next((
            part for part in rig
            if isinstance(part, dict)
            and str(part.get("id", "")).lower() in {"mouth", "lips"}
            and {"closed", "half", "open"}.issubset(set((part.get("states") or {}).keys()))
        ), None)
        if mouth is not None:
            eligible.append({"character_id": str(character_id), "part_id": str(mouth["id"])})

    requested = str((voice or {}).get("speaker_character_id") or "").strip()
    if requested:
        return next((item for item in eligible if item["character_id"] == requested), None)
    return eligible[0] if len(eligible) == 1 else None


def apply_configured_phoneme_alignment(
    animation_project: dict[str, Any],
    voice: dict[str, Any],
    audio_file: str | Path,
    *,
    env: Any = os.environ,
    aligner_factory: Callable[..., Any] = MontrealForcedAligner,
) -> dict[str, Any] | None:
    """Attach absolute-timeline phoneme events when voice.phoneme_alignment.enabled.

    Required voice fields: transcript, speaker_character_id. Model paths may be
    supplied in the project config or UNTRACED_MFA_* environment variables.
    The selected character must own a mouth rig part. Missing models fail closed.
    """
    config = voice.get("phoneme_alignment") if isinstance(voice, dict) else None
    if not isinstance(config, dict) or config.get("enabled") is not True:
        return None

    transcript = str(voice.get("transcript") or "").strip()
    character_id = str(config.get("speaker_character_id") or voice.get("speaker_character_id") or "").strip()
    acoustic_model = str(config.get("acoustic_model") or env.get("UNTRACED_MFA_ACOUSTIC_MODEL", "")).strip()
    dictionary = str(config.get("dictionary") or env.get("UNTRACED_MFA_DICTIONARY", "")).strip()
    phone_tier = str(config.get("phone_tier") or env.get("UNTRACED_MFA_PHONE_TIER", "phones")).strip()
    if not transcript:
        raise AutomaticLipSyncError("Phoneme alignment is enabled but the approved voice.transcript is missing.")
    if not character_id:
        raise AutomaticLipSyncError("Phoneme alignment requires an explicit speaker_character_id.")
    if not acoustic_model or not dictionary:
        raise AutomaticLipSyncError("Phoneme alignment is enabled but compatible local MFA acoustic model/dictionary paths are not configured.")

    characters = animation_project.get("characters")
    character = characters.get(character_id) if isinstance(characters, dict) else None
    rig = character.get("rig") if isinstance(character, dict) else None
    mouth = next((part for part in rig or [] if isinstance(part, dict) and str(part.get("id")) == "mouth"), None)
    if not isinstance(mouth, dict) or not isinstance(mouth.get("states"), dict) or not mouth["states"]:
        raise AutomaticLipSyncError(f"Speaker {character_id!r} has no declared mouth rig states.")

    audio = Path(audio_file).expanduser().resolve()
    if not audio.is_file() or audio.stat().st_size <= 0:
        raise AutomaticLipSyncError("Narration audio is missing or empty for phoneme alignment.")
    duration = _audio_duration(audio)
    try:
        aligner = aligner_factory(
            acoustic_model=acoustic_model,
            dictionary=dictionary,
            phone_tier=phone_tier,
            timeout_seconds=int(config.get("timeout_seconds", 900)),
        )
        aligned = aligner.align(audio, transcript)
    except (ForcedAlignmentError, OSError, ValueError, subprocess.SubprocessError) as exc:
        raise AutomaticLipSyncError("Local MFA phoneme alignment failed: " + str(exc)) from exc

    events = aligned.get("phoneme_events") if isinstance(aligned, dict) else None
    if not isinstance(events, list) or not events:
        raise AutomaticLipSyncError("MFA returned no timed phoneme events.")
    last_end = 0.0
    for index, event in enumerate(events, start=1):
        try:
            start, end = float(event["start"]), float(event["end"])
            label = str(event["phoneme"]).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise AutomaticLipSyncError(f"MFA event {index} is malformed.") from exc
        if not label or not math.isfinite(start) or not math.isfinite(end) or start < last_end - 1e-6 or end <= start or end > duration + 0.08:
            raise AutomaticLipSyncError(f"MFA event {index} has invalid or overlapping narration timing.")
        last_end = end

    animation_project["audio_lipsync"] = {
        "character_id": character_id,
        "part_id": "mouth",
        "phoneme_events": events,
        "silence_state": "closed" if "closed" in mouth["states"] else None,
        "phoneme_map": config.get("phoneme_map"),
        "alignment": {
            "status": "phonemes_aligned",
            "aligner": "Montreal Forced Aligner",
            "duration_seconds": round(duration, 3),
            "phoneme_count": len(events),
            "transcript_source": "approved_voice_transcript",
        },
    }
    return animation_project["audio_lipsync"]["alignment"]
