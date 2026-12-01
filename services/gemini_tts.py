"""Gemini TTS integration for UNTRACED AI Content Studio.

Requires GOOGLE_API_KEY (or GEMINI_API_KEY) and the google-genai package.
Gemini 3.8 Flash TTS returns WAV audio by default. Long scripts are split
at paragraph boundaries and generated chunk-by-chunk to avoid oversized calls.
"""
from __future__ import annotations

import os
import re
import wave
from pathlib import Path
from typing import Iterable


DEFAULT_MODEL = "gemini-3.8-flash-tts"
DEFAULT_VOICE = "Kore"


def split_text(text: str, max_chars: int = 2600) -> list[str]:
    """Split narration on paragraph/sentence boundaries without dropping text."""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Narration text is empty.")
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200.")

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", cleaned) if p.strip()]
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        units = re.split(r"(?<=[.!?।])\s+", paragraph)
        for unit in units:
            unit = unit.strip()
            if not unit:
                continue
            if len(unit) > max_chars:
                # Hard split only for an exceptionally long sentence.
                pieces = [unit[i:i + max_chars] for i in range(0, len(unit), max_chars)]
            else:
                pieces = [unit]
            for piece in pieces:
                candidate = f"{current} {piece}".strip()
                if current and len(candidate) > max_chars:
                    chunks.append(current)
                    current = piece
                else:
                    current = candidate
        if current and len(current) >= max_chars * 0.8:
            chunks.append(current)
            current = ""

    if current:
        chunks.append(current)
    return chunks


def _get_audio_bytes(response) -> bytes:
    candidates = getattr(response, "candidates", None) or []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        for part in (getattr(content, "parts", None) or []):
            inline = getattr(part, "inline_data", None)
            data = getattr(inline, "data", None) if inline else None
            if data:
                return data if isinstance(data, bytes) else bytes(data)
    raise RuntimeError("Gemini returned no audio data. Retry with a shorter narration chunk.")


def _write_pcm_wav(raw: bytes, destination: Path, sample_rate: int = 24000) -> None:
    with wave.open(str(destination), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(raw)


def _join_wav_files(parts: Iterable[Path], destination: Path) -> None:
    paths = list(parts)
    if not paths:
        raise ValueError("No generated audio chunks to join.")
    with wave.open(str(paths[0]), "rb") as first:
        params = first.getparams()
        frames = [first.readframes(first.getnframes())]
    for path in paths[1:]:
        with wave.open(str(path), "rb") as wav:
            if wav.getparams()[:3] != params[:3]:
                raise RuntimeError("Gemini audio chunks have incompatible WAV formats.")
            frames.append(wav.readframes(wav.getnframes()))
    with wave.open(str(destination), "wb") as output:
        output.setparams(params)
        for frame_data in frames:
            output.writeframes(frame_data)


def generate_narration(
    text: str,
    output_path: str,
    voice: str = DEFAULT_VOICE,
    style: str = "Natural, clear documentary narration. Steady pace and expressive but restrained delivery.",
    model: str = DEFAULT_MODEL,
) -> str:
    """Generate narration WAV using Gemini TTS; returns the output path."""
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        try:
            import streamlit as st
            api_key = st.secrets.get("GOOGLE_API_KEY") or st.secrets.get("GEMINI_API_KEY")
        except Exception:
            api_key = None
    if not api_key:
        raise RuntimeError("Set GOOGLE_API_KEY in Streamlit Cloud Secrets.")

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError("Install the google-genai package to use Gemini TTS.") from exc

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    chunks = split_text(text)
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    generated: list[Path] = []

    try:
        for index, chunk in enumerate(chunks, start=1):
            response = client.models.generate_content(
                model=model,
                contents=f"Read the following narration aloud. Direction: {style}\n\nNarration:\n{chunk}",
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                voice_name=voice
                            )
                        )
                    ),
                ),
            )
            audio = _get_audio_bytes(response)
            part_path = destination.with_name(
                f"{destination.stem}.part{index:03d}.wav"
            )
            # Gemini 3.8 TTS unary responses are WAV by default.
            if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
                part_path.write_bytes(audio)
            else:
                _write_pcm_wav(audio, part_path)
            generated.append(part_path)

        _join_wav_files(generated, destination)
        return str(destination)
    finally:
        for path in generated:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
