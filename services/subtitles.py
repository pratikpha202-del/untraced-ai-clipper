"""SRT subtitle generation from Whisper transcription."""
from __future__ import annotations

from pathlib import Path


def _timestamp(seconds: float) -> str:
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def create_srt(audio_path: str, output_path: str, model_size: str = "base") -> str:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("Install faster-whisper to generate subtitles.") from exc

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio_path, vad_filter=True)
    lines = []
    index = 0
    for segment in segments:
        text = (segment.text or "").strip()
        if not text:
            continue
        index += 1
        lines.extend([
            str(index),
            f"{_timestamp(segment.start)} --> {_timestamp(segment.end)}",
            text,
            "",
        ])
    if not index:
        raise RuntimeError("Whisper did not detect speech in the narration.")
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines), encoding="utf-8")
    return str(destination)
