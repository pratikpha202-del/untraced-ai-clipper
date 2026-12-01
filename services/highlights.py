"""Transcript-guided highlight selection for vertical clips.

Uses Whisper for timing and Gemini for semantic ranking when an API key is
configured. Falls back to transparent heuristic ranking when Gemini is absent.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path


def _api_key() -> str | None:
    key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if key:
        return key
    try:
        import streamlit as st
        return st.secrets.get("GOOGLE_API_KEY") or st.secrets.get("GEMINI_API_KEY")
    except Exception:
        return None


def _overlaps_excluded(start: float, clip_seconds: int,
                       exclude_ranges: list[tuple[float, float]] | None) -> bool:
    end = start + clip_seconds
    return any(start < float(block_end) and end > float(block_start)
               for block_start, block_end in (exclude_ranges or []))


def _fallback_starts(duration: float, count: int, clip_seconds: int,
                     exclude_ranges: list[tuple[float, float]] | None = None,
                     existing_starts: list[float] | None = None) -> list[float]:
    max_start = max(0.0, duration - clip_seconds)
    chosen: list[float] = list(existing_starts or [])
    for index in range(101):
        start = max_start * index / 100
        if (not _overlaps_excluded(start, clip_seconds, exclude_ranges)
                and all(abs(start - previous) >= clip_seconds * 0.75 for previous in chosen)):
            chosen.append(start)
        if len(chosen) == count:
            return sorted(chosen)
    raise ValueError("Not enough distinct moments remain after excluding the existing Shorts/Reels. Reduce the Facebook teaser count or clip length.")


def select_highlight_starts(video_path: str, count: int = 2,
                            clip_seconds: int = 40,
                            exclude_ranges: list[tuple[float, float]] | None = None) -> list[float]:
    source = Path(video_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if not 1 <= count <= 5 or not 20 <= clip_seconds <= 60:
        raise ValueError("Use 1–5 clips, each 20–60 seconds.")

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
        check=True, capture_output=True, text=True,
    )
    duration = float(probe.stdout.strip())
    if duration < clip_seconds:
        raise ValueError("Source video is shorter than the requested clip.")

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("Install faster-whisper for transcript-based highlights.") from exc

    with tempfile.TemporaryDirectory(prefix="untraced_highlights_") as temp:
        audio_path = str(Path(temp) / "source.wav")
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-y", "-i", str(source), "-vn",
             "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", audio_path],
            check=True, capture_output=True, text=True,
        )
        model = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(audio_path, vad_filter=True)
        transcript = [
            {"start": float(s.start), "end": float(s.end), "text": s.text.strip()}
            for s in segments if s.text and s.text.strip()
        ]

    if not transcript:
        return _fallback_starts(duration, count, clip_seconds, exclude_ranges)

    # Candidate windows begin near spoken segments, not arbitrary file offsets.
    candidate_stride = max(1, len(transcript) // 40)
    candidate_starts = sorted({
        round(max(0.0, min(duration - clip_seconds, item["start"] - 3.0)), 2)
        for index, item in enumerate(transcript)
        if index % candidate_stride == 0
    })
    candidates = []
    hook_words = {
        "secret", "truth", "never", "why", "how", "imagine", "danger",
        "mystery", "mistake", "surprising", "hidden", "revealed", "लेकिन",
        "क्यों", "रहस्य", "सच", "कधी", "का", "गुपित", "धक्का",
    }
    for index, start in enumerate(candidate_starts):
        end = start + clip_seconds
        lines = [s["text"] for s in transcript if s["end"] > start and s["start"] < end]
        text = " ".join(lines)
        words = text.split()
        lowered = text.lower()
        score = min(len(words), 150) / 15
        score += sum(2 for word in hook_words if word in lowered)
        score += 1.5 if "?" in text or "!" in text else 0
        candidates.append({"id": index, "start": start, "text": text[:1200], "score": score})

    selected_ids: list[int] = []
    key = _api_key()
    if key:
        try:
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=key)
            response = client.models.generate_content(
                model=os.getenv("GEMINI_TEXT_MODEL", "gemini-3.8-flash"),
                contents=(
                    "Select the best distinct short-video moments from these transcript "
                    "windows. Prefer a strong hook, a self-contained payoff, useful or "
                    "surprising content, and natural spoken flow. Avoid overlapping "
                    "windows. Return JSON only as {\"selected_ids\":[integers]} with "
                    f"exactly {count} IDs. Candidates: {json.dumps(candidates, ensure_ascii=False)}"
                ),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                    max_output_tokens=300,
                ),
            )
            selected_ids = json.loads(response.text or "{}").get("selected_ids", [])
        except Exception:
            selected_ids = []

    ranked = []
    if selected_ids:
        by_id = {item["id"]: item for item in candidates}
        ranked = [by_id[item] for item in selected_ids if item in by_id]
    if len(ranked) < count:
        ranked.extend(sorted(candidates, key=lambda item: item["score"], reverse=True))

    chosen = []
    for item in ranked:
        start = float(item["start"])
        if (not _overlaps_excluded(start, clip_seconds, exclude_ranges)
                and all(abs(start - previous) >= clip_seconds * 0.75 for previous in chosen)):
            chosen.append(start)
        if len(chosen) == count:
            break
    if len(chosen) < count:
        for start in _fallback_starts(duration, count - len(chosen), clip_seconds, exclude_ranges, chosen):
            if all(abs(start - previous) >= clip_seconds * 0.75 for previous in chosen):
                chosen.append(start)
            if len(chosen) == count:
                break
    if len(chosen) < count:
        raise ValueError("Not enough distinct moments remain after excluding the existing Shorts/Reels. Reduce the Facebook teaser count or clip length.")
    return sorted(chosen[:count])
