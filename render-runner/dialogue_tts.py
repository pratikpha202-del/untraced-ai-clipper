"""CPU-only scene dialogue generation and narration mixing for UNTRACED."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from services.dialogue_audio import DialogueAudioPipeline
from services.mithi_edge_tts import MithiEdgeSessionSynthesizer
from services.tts_text import sanitize_tts_text
from untraced_2d_engine.engine import _ffmpeg_subprocess_env


LANGUAGE_CODES = {
    "marathi": "mr", "mr": "mr",
    "hindi": "hi", "hi": "hi",
    "english": "en", "en": "en",
    "bengali": "bn", "bn": "bn",
    "gujarati": "gu", "gu": "gu",
    "kannada": "kn", "kn": "kn",
    "malayalam": "ml", "ml": "ml",
    "odia": "or", "or": "or",
    "punjabi": "pa", "pa": "pa",
    "tamil": "ta", "ta": "ta",
    "telugu": "te", "te": "te",
}
MALE_VOICES = ("satvik", "anirban", "nakul", "vasant", "siddhant")
FEMALE_VOICES = ("charvi", "ahana", "vaidehi", "malini", "jahnavi")


def _language_code(value: Any) -> str:
    key = str(value or "").strip().lower()
    code = LANGUAGE_CODES.get(key)
    if not code:
        raise ValueError("Mithi Edge does not support the selected script language: " + key)
    return code


def _dialogue_voice_profiles(characters: list[dict[str, Any]], used_ids: set[str]) -> dict[str, str]:
    profiles: dict[str, str] = {}
    used_voices: set[str] = set()
    all_voices = MALE_VOICES + FEMALE_VOICES
    for character in characters:
        character_id = str(character.get("id") or character.get("character_id") or "").strip()
        if not character_id or character_id not in used_ids:
            continue
        voice_profile = character.get("voice_profile") or {}
        perceived = str(voice_profile.get("perceived_gender") or "").lower()
        if perceived in {"masculine", "male"}:
            pool = MALE_VOICES
        elif perceived in {"feminine", "female"}:
            pool = FEMALE_VOICES
        else:
            pool = all_voices
        selected = next((voice for voice in pool if voice not in used_voices), None)
        if selected is None:
            # Preserve perceived gender for large casts, reusing a stable voice
            # within that profile rather than switching to a mismatched voice.
            selected = pool[len(profiles) % len(pool)]
        profiles[character_id] = selected
        used_voices.add(selected)
    missing = used_ids.difference(profiles)
    if missing:
        raise ValueError("Dialogue speakers are missing from the locked Character Bible: " + ", ".join(sorted(missing)))
    return profiles


def _probe_audio_duration_seconds(audio_file: str | Path) -> float:
    """Read the actual narration runtime so queued projects need no duplicate duration field."""
    audio_path = Path(audio_file).resolve()
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
        check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env(),
    )
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("Could not read the saved narration audio duration.") from exc
    if duration <= 0:
        raise ValueError("Saved narration audio has no playable duration.")
    return duration


def build_dialogue_plan(
    project: dict[str, Any], *, narration_duration_seconds: float | None = None
) -> dict[str, Any]:
    """Convert saved scene dialogue into a scene-timed, language-correct TTS plan."""
    production = project.get("production") or {}
    scenes = production.get("scenes") or []
    characters = (production.get("character_bible") or {}).get("characters") or []
    if not isinstance(scenes, list) or not isinstance(characters, list):
        raise ValueError("Saved scenes and Character Bible are required for dialogue synthesis.")
    language = _language_code((project.get("script") or {}).get("language"))
    lines_by_scene: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    speaker_ids: set[str] = set()
    for scene in sorted(scenes, key=lambda item: int(item.get("scene") or 0)):
        lines = []
        for line in scene.get("dialogues") or []:
            speaker_id = str(line.get("speaker_id") or "").strip()
            text = sanitize_tts_text(line.get("text", ""))
            if not speaker_id:
                raise ValueError("Every dialogue line must have a locked speaker_id.")
            speaker_ids.add(speaker_id)
            lines.append({**line, "speaker_id": speaker_id, "text": text})
        if lines:
            lines_by_scene.append((scene, lines))
    if not lines_by_scene:
        return {"dialogue": [], "voice_profiles": {}, "duration_seconds": 0.0, "language": language}

    voice = project.get("voice") or {}
    flow = project.get("flow") or {}
    animatic = flow.get("animatic") or {}
    visual = (animatic.get("tracks") or {}).get("visual") or []
    timing_by_scene = {int(item.get("scene")): item for item in visual if item.get("scene") is not None}
    duration = float(
        voice.get("duration_seconds") or animatic.get("runtime_seconds")
        or narration_duration_seconds or 0
    )
    if duration <= 0:
        raise ValueError("Narration duration or saved animatic runtime is required to time character dialogue.")

    dialogue: list[dict[str, Any]] = []
    total_scenes = max(1, len(scenes))
    dialogue_cursor = 0.0
    for scene_index, (scene, lines) in enumerate(lines_by_scene):
        scene_no = int(scene.get("scene") or 0)
        timing = timing_by_scene.get(scene_no) or scene
        fallback_index = max(0, scene_no - 1) if scene_no > 0 else scene_index
        start = float(timing.get("start_seconds", fallback_index * duration / total_scenes))
        end = float(timing.get("end_seconds", (fallback_index + 1) * duration / total_scenes))
        if end <= start or start >= duration:
            raise ValueError("Scene " + str(scene_no) + " has invalid saved dialogue timing.")
        end = min(end, duration)
        # Keep dialogue turns chronological and leave a natural half-second beat.
        # Speech duration is estimated from word count; this avoids stacking two
        # long clips at the same scene midpoint when exact phoneme alignment is absent.
        dialogue_cursor = max(dialogue_cursor, start + min(0.25, (end - start) * 0.05))
        for line in lines:
            if dialogue_cursor >= duration:
                raise ValueError("Character dialogue extends beyond the approved narration runtime.")
            speaker_id = line["speaker_id"]
            estimated_speech_seconds = max(0.8, len(line["text"].split()) / 2.8)
            dialogue.append({
                "character_id": speaker_id,
                "language": language,
                "text": line["text"],
                "start_seconds": dialogue_cursor,
                "end_seconds": round(dialogue_cursor + estimated_speech_seconds, 4),
                "scene_end_seconds": round(end, 4),
                "estimated_duration_seconds": round(estimated_speech_seconds, 4),
            })
            dialogue_cursor += estimated_speech_seconds + 0.5
    profiles = _dialogue_voice_profiles(characters, speaker_ids)
    return {
        "dialogue": dialogue,
        "voice_profiles": profiles,
        "duration_seconds": duration,
        "language": language,
    }


def render_dialogue_track(
    project: dict[str, Any],
    *,
    model_dir: str | Path,
    output_file: str | Path,
    threads: int = 2,
    model_factory=None,
    narration_file: str | Path | None = None,
) -> dict[str, Any] | None:
    narration_duration = (
        _probe_audio_duration_seconds(narration_file) if narration_file is not None else None
    )
    plan = build_dialogue_plan(project, narration_duration_seconds=narration_duration)
    if not plan["dialogue"]:
        return None
    synthesizer = MithiEdgeSessionSynthesizer(
        model_dir, device="cpu", threads=threads, model_factory=model_factory
    )
    pipeline = DialogueAudioPipeline(synthesizer)
    return pipeline.render(
        plan["dialogue"],
        voice_profiles=plan["voice_profiles"],
        output_file=output_file,
        duration_seconds=plan["duration_seconds"],
        sample_rate=24000,
    )


def mix_narration_and_dialogue(
    narration_file: str | Path,
    dialogue_file: str | Path,
    output_file: str | Path,
    *,
    dialogue_timeline: list[dict[str, Any]] | None = None,
) -> Path:
    """Mix speech buses sequentially; narration is muted while a character speaks."""
    narration = Path(narration_file).resolve()
    dialogue = Path(dialogue_file).resolve()
    output = Path(output_file).resolve()
    if not narration.is_file() or not dialogue.is_file():
        raise ValueError("Both narration and dialogue WAV files must exist before mixing.")
    output.parent.mkdir(parents=True, exist_ok=True)
    narration_duration = _probe_audio_duration_seconds(narration)
    dialogue_duration = _probe_audio_duration_seconds(dialogue)
    mix_duration = max(narration_duration, dialogue_duration)
    mute_windows = []
    for segment in dialogue_timeline or []:
        try:
            start = max(0.0, float(segment.get("start_seconds")))
            end = min(mix_duration, float(segment.get("mute_end_seconds", segment.get("scene_end_seconds", segment.get("end_seconds")))))
        except (TypeError, ValueError, AttributeError):
            continue
        if end > start:
            mute_windows.append(f"between(t\\,{start:.4f}\\,{end:.4f})")
    narration_volume = "0.82" if not mute_windows else "if(" + "+".join(mute_windows) + "\\,0\\,0.82)"
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(narration), "-i", str(dialogue),
        "-filter_complex",
        f"[0:a]aresample=24000,volume='{narration_volume}',apad,atrim=duration={mix_duration:.6f}[narr];"
        f"[1:a]aresample=24000,volume=1.12,apad,atrim=duration={mix_duration:.6f}[dlg];"
        "[narr][dlg]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,"
        "alimiter=limit=0.95[out]",
        "-map", "[out]", "-t", f"{mix_duration:.6f}",
        "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
        str(output),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
    if not output.is_file() or output.stat().st_size <= 44:
        raise RuntimeError("Dialogue/narration mix did not produce a valid WAV file.")
    return output
