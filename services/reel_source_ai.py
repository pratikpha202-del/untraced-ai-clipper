"""Transcribe source dialogue verbatim and synthesize it with a free AI voice."""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def transcribe_source(source: Path) -> tuple[str, str]:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("faster-whisper is required for source Reel transcription.") from exc
    model = WhisperModel("tiny", device="cpu", compute_type="int8", cpu_threads=2)
    segments, info = model.transcribe(str(source), beam_size=3, vad_filter=True)
    transcript = " ".join(segment.text.strip() for segment in segments if segment.text.strip())
    if len(transcript.split()) < 5:
        raise RuntimeError("The source Reel did not contain enough clear speech to create a rewritten script.")
    return transcript, str(getattr(info, "language", "en") or "en").lower()


def target_language(code: str, detected: str) -> tuple[str, str]:
    selected = str(code or "auto").lower()
    if selected == "auto":
        selected = detected[:2]
    options = {
        "mr": ("Marathi", "mr-IN-AarohiNeural"),
        "hi": ("Hindi", "hi-IN-SwaraNeural"),
        "en": ("English", "en-US-AriaNeural"),
    }
    return options.get(selected, options["en"])


def generate_original_script(transcript: str, language: str, duration: int, api_key: str = "") -> str:
    """Return the verbatim source transcript; never rewrite or summarize dialogue."""
    exact_dialogue = " ".join(str(transcript or "").split())
    if len(exact_dialogue.split()) < 5:
        raise RuntimeError("The source Reel did not contain enough clear speech to synthesize.")
    return exact_dialogue


async def synthesize_ai_voice(script: str, voice: str, output: Path) -> None:
    try:
        import edge_tts
    except ImportError as exc:
        raise RuntimeError("edge-tts is required for AI narration.") from exc
    output.parent.mkdir(parents=True, exist_ok=True)
    await edge_tts.Communicate(script, voice=voice, rate="+0%").save(str(output))
    if not output.is_file() or output.stat().st_size < 1024:
        raise RuntimeError("AI narration audio was not created.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--language", default="auto", choices=["auto", "mr", "hi", "en"])
    parser.add_argument("--duration", type=int, default=30, choices=[15, 30, 60])
    parser.add_argument("--script-output", default="/tmp/reel_script.txt")
    parser.add_argument("--audio-output", default="/tmp/reel_narration.mp3")
    args = parser.parse_args()

    source = Path(args.source)
    if not source.is_file() or source.stat().st_size <= 0:
        raise SystemExit("Source Reel file is missing or empty.")
    transcript, detected = transcribe_source(source)
    language, voice = target_language(args.language, detected)
    script = generate_original_script(transcript, language, args.duration)
    script_path = Path(args.script_output)
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_path.write_text(script, encoding="utf-8")
    asyncio.run(synthesize_ai_voice(script, voice, Path(args.audio_output)))
    print("AI source Reel script and narration created.")
    print("Detected source language:", detected, "| Output language:", language)
    print("Script word count:", len(script.split()))
    print("Approved output voice:", voice)


if __name__ == "__main__":
    main()
