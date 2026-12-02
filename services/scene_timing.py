"""Word-level Whisper alignment for narration-synchronised scene changes."""
from __future__ import annotations

import re
import subprocess
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable


def _tokens(value: str) -> list[str]:
    return [token.casefold() for token in re.findall(r"[^\W_]+(?:['’][^\W_]+)?", str(value), flags=re.UNICODE)]


def allocate_scene_durations(
    script_text: str,
    whisper_words: Iterable[dict],
    scene_count: int,
    audio_duration: float,
    minimum_match_ratio: float = 0.55,
    scene_beats: list[str] | None = None,
) -> list[float]:
    """Map script word positions to Whisper word timestamps and split at matched boundaries."""
    script_tokens = _tokens(script_text)
    words = list(whisper_words)
    transcript_tokens = [_tokens(word.get("text", "")) for word in words]
    flattened_tokens: list[str] = []
    token_times: list[tuple[float, float]] = []
    for word, tokens in zip(words, transcript_tokens):
        if not tokens:
            continue
        start = float(word["start"])
        end = float(word["end"])
        if end <= start:
            continue
        for token in tokens:
            flattened_tokens.append(token)
            token_times.append((start, end))

    duration = float(audio_duration)
    if not script_tokens:
        raise ValueError("The narration script is empty; cannot align scene timing.")
    if not 1 <= int(scene_count) <= len(script_tokens):
        raise ValueError("Scene count must be between 1 and the number of script words.")
    if duration <= 0:
        raise ValueError("Audio duration must be positive.")
    if not flattened_tokens:
        raise ValueError("Whisper did not return word-level timestamps.")

    matcher = SequenceMatcher(a=script_tokens, b=flattened_tokens, autojunk=False)
    mapping: dict[int, tuple[float, float]] = {}
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            mapping[block.a + offset] = token_times[block.b + offset]

    match_ratio = len(mapping) / len(script_tokens)
    if match_ratio < minimum_match_ratio:
        raise ValueError(
            f"Whisper transcript matched only {match_ratio:.0%} of the script. "
            "Check that the generated narration matches the approved script and retry."
        )

    known = sorted(mapping)
    for index in range(len(script_tokens)):
        if index in mapping:
            continue
        left = max((item for item in known if item < index), default=None)
        right = min((item for item in known if item > index), default=None)
        if left is None and right is None:
            raise ValueError("Could not align script words to narration timestamps.")
        if left is None:
            right_start = mapping[right][0]
            ratio = index / max(1, right)
            point = max(0.0, right_start * ratio)
        elif right is None:
            left_end = mapping[left][1]
            remaining = len(script_tokens) - 1 - left
            ratio = (index - left) / max(1, remaining)
            point = left_end + (duration - left_end) * ratio
        else:
            left_end = mapping[left][1]
            right_start = mapping[right][0]
            ratio = (index - left) / (right - left)
            point = left_end + max(0.0, right_start - left_end) * ratio
        mapping[index] = (point, point)

    beat_word_counts = None
    if scene_beats is not None:
        if len(scene_beats) != scene_count:
            raise ValueError("Scene narration beats must match the number of scene images.")
        beat_tokens = [_tokens(beat) for beat in scene_beats]
        flattened_beats = [token for beat in beat_tokens for token in beat]
        if flattened_beats != script_tokens:
            raise ValueError("Scene narration beats do not exactly cover the current script in order. Rebuild the scene prompts.")
        beat_word_counts = [len(beat) for beat in beat_tokens]

    boundaries = [0.0]
    cumulative_words = 0
    for scene_index in range(1, scene_count):
        if beat_word_counts is not None:
            cumulative_words += beat_word_counts[scene_index - 1]
            next_word_index = cumulative_words
        else:
            next_word_index = round(scene_index * len(script_tokens) / scene_count)
        previous_end = mapping[next_word_index - 1][1]
        next_start = mapping[next_word_index][0]
        boundary = (previous_end + next_start) / 2
        boundaries.append(min(duration, max(boundaries[-1], boundary)))
    boundaries.append(duration)

    durations = [round(boundaries[i + 1] - boundaries[i], 3) for i in range(scene_count)]
    if any(value <= 0 for value in durations):
        raise ValueError("Whisper timing produced a zero-length scene; reduce the number of images.")
    # Keep the sum exact after millisecond rounding.
    durations[-1] = round(duration - sum(durations[:-1]), 3)
    if durations[-1] <= 0:
        raise ValueError("Whisper timing left no duration for the final scene.")
    return durations


def scene_durations_from_whisper(
    audio_path: str,
    script_text: str,
    scene_count: int,
    model_size: str = "base",
    scene_beats: list[str] | None = None,
) -> list[float]:
    """Transcribe audio with word timestamps and return one duration per scene image."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("Install faster-whisper to sync scene changes to narration.") from exc

    audio = Path(audio_path)
    if not audio.is_file():
        raise FileNotFoundError(f"Narration audio not found: {audio}")

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
        check=True, capture_output=True, text=True,
    )
    duration = float(probe.stdout.strip())
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(
        str(audio), word_timestamps=True, vad_filter=True,
    )
    words = []
    for segment in segments:
        for word in (getattr(segment, "words", None) or []):
            text = (getattr(word, "word", "") or "").strip()
            start = getattr(word, "start", None)
            end = getattr(word, "end", None)
            if text and start is not None and end is not None:
                words.append({"text": text, "start": float(start), "end": float(end)})
    return allocate_scene_durations(
        script_text, words, scene_count, duration, scene_beats=scene_beats
    )
