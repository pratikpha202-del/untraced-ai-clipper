"""Scene-timed dialogue synthesis orchestration for UNTRACED.

The pipeline is model-agnostic: a local TTS backend is injected as a callable.
It creates one clip per dialogue line, then mixes the clips at their authored
scene offsets into a single timeline WAV. No network or paid service is used
by this module.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from services.tts_text import sanitize_tts_text


class DialogueAudioError(RuntimeError):
    """Raised when dialogue metadata or local synthesis fails."""


Synthesizer = Callable[[str, str, str, Path], Any]


def _positive_number(value: Any, label: str, *, allow_zero: bool = False) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise DialogueAudioError(f"{label} must be numeric") from exc
    if not math.isfinite(number) or (number < 0 if allow_zero else number <= 0):
        raise DialogueAudioError(f"{label} must be {'non-negative' if allow_zero else 'positive'}")
    return number


def _resolve_voice(
    character_id: str,
    language: str,
    voice_profiles: dict[str, Any],
    explicit_voice: Any = None,
) -> str:
    if explicit_voice is not None:
        voice = str(explicit_voice).strip()
        if voice:
            return voice
    profile = voice_profiles.get(character_id)
    if isinstance(profile, str) and profile.strip():
        return profile.strip()
    if isinstance(profile, dict):
        voice = profile.get(language) or profile.get("default")
        if isinstance(voice, str) and voice.strip():
            return voice.strip()
    raise DialogueAudioError(
        f"no voice profile for character {character_id!r} and language {language!r}"
    )


class DialogueAudioPipeline:
    """Synthesize dialogue clips and place them on one scene-aligned timeline."""

    def __init__(self, synthesizer: Synthesizer) -> None:
        if not callable(synthesizer):
            raise DialogueAudioError("a local synthesizer callable is required")
        self.synthesizer = synthesizer

    def render(
        self,
        dialogue: list[dict[str, Any]],
        *,
        voice_profiles: dict[str, Any],
        output_file: str | Path,
        duration_seconds: float,
        sample_rate: int = 24000,
    ) -> dict[str, Any]:
        duration = _positive_number(duration_seconds, "duration_seconds")
        if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or sample_rate < 8000:
            raise DialogueAudioError("sample_rate must be an integer of at least 8000 Hz")
        if not isinstance(dialogue, list) or not dialogue:
            raise DialogueAudioError("dialogue must contain at least one line")
        if not isinstance(voice_profiles, dict):
            raise DialogueAudioError("voice_profiles must be an object")

        normalized: list[dict[str, Any]] = []
        for index, item in enumerate(dialogue, start=1):
            if not isinstance(item, dict):
                raise DialogueAudioError(f"dialogue line {index} must be an object")
            character_id = str(item.get("character_id", "")).strip()
            language = str(item.get("language", "")).strip().lower()
            try:
                text = sanitize_tts_text(item.get("text", ""))
            except ValueError as exc:
                raise DialogueAudioError(f"dialogue line {index}: {exc}") from exc
            if not character_id or not language or not text:
                raise DialogueAudioError(
                    f"dialogue line {index} requires character_id, language and text"
                )
            start = _positive_number(item.get("start_seconds", 0), f"dialogue line {index} start_seconds", allow_zero=True)
            if start >= duration:
                raise DialogueAudioError(f"dialogue line {index} starts outside the episode")
            voice = _resolve_voice(character_id, language, voice_profiles, item.get("voice_id"))
            normalized.append({
                "index": index,
                "character_id": character_id,
                "language": language,
                "text": text,
                "source_text": str(item.get("text", "")),
                "start_seconds": start,
                "voice_id": voice,
            })

        target = Path(output_file).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise DialogueAudioError("ffmpeg is required to mix dialogue clips")

        with tempfile.TemporaryDirectory(prefix="untraced-dialogue-", dir=target.parent) as temp:
            work = Path(temp)
            clips: list[Path] = []
            for line in normalized:
                clip = work / f"line_{line['index']:04d}.wav"
                try:
                    self.synthesizer(line["text"], line["language"], line["voice_id"], clip)
                except Exception as exc:
                    raise DialogueAudioError(
                        f"TTS failed for dialogue line {line['index']}: {exc}"
                    ) from exc
                if not clip.is_file() or clip.stat().st_size <= 44:
                    raise DialogueAudioError(
                        f"TTS backend did not create a valid audio file for line {line['index']}"
                    )
                clips.append(clip)

            filter_parts: list[str] = []
            mix_inputs: list[str] = []
            command: list[str] = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
            for index, (line, clip) in enumerate(zip(normalized, clips)):
                command.extend(["-i", str(clip)])
                delay_ms = round(line["start_seconds"] * 1000)
                filter_parts.append(
                    f"[{index}:a]aresample={sample_rate},adelay={delay_ms}:all=1[a{index}]"
                )
                mix_inputs.append(f"[a{index}]")
            filter_parts.append(
                f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=longest:"
                f"normalize=0,apad,atrim=duration={duration:.6f}[mix]"
            )
            temporary_output = work / "dialogue_timeline.wav"
            # Keep the potentially large scene-timed filter graph out of argv.
            # FFmpeg's -filter_complex_script reads it from a temp file, avoiding
            # the OS ARG_MAX limit for episodes with many dialogue segments.
            filter_script = work / "dialogue_filter_complex.txt"
            filter_script.write_text(";".join(filter_parts), encoding="utf-8")
            command.extend([
                "-filter_complex_script", str(filter_script),
                "-map", "[mix]", "-ar", str(sample_rate), "-ac", "1",
                "-c:a", "pcm_s16le", str(temporary_output),
            ])
            try:
                subprocess.run(command, check=True, capture_output=True, text=True)
            except Exception as exc:
                raise DialogueAudioError(f"could not mix dialogue timeline: {exc}") from exc
            if not temporary_output.is_file() or temporary_output.stat().st_size <= 44:
                raise DialogueAudioError("FFmpeg did not create the dialogue timeline WAV")
            temporary_output.replace(target)

        return {
            "status": "dialogue_audio_rendered",
            "output_file": str(target),
            "duration_seconds": duration,
            "sample_rate": sample_rate,
            "channels": 1,
            "line_count": len(normalized),
            "segments": [
                {
                    "character_id": line["character_id"],
                    "language": line["language"],
                    "voice_id": line["voice_id"],
                    "start_seconds": line["start_seconds"],
                    "text": line["text"],
                }
                for line in normalized
            ],
            "notes": [
                "Voice generation is delegated to the injected local TTS backend.",
                "Dialogue is mixed at authored start times; accurate phoneme-level lip-sync is a separate stage.",
            ],
        }
