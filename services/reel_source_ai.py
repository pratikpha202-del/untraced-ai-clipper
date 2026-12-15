"""Create a fresh AI-scripted, AI-voiced Reel from source-video visuals."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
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


def generate_original_script(transcript: str, language: str, duration: int, api_key: str) -> str:
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is missing; cannot generate the original AI Reel script.")
    prompt = (
        "Rewrite the following source-video transcript as a completely fresh, original short-form Reel narration in "
        + language + ". Target duration: " + str(duration) + " seconds. "
        "Open with a strong, specific hook. Keep the central facts and meaning, remove filler and repetition, "
        "and create a clear payoff. Do not invent facts or add claims absent from the transcript. "
        "Use natural spoken language and short sentences. Do not include headings, scene directions, timestamps, "
        "markdown, quotation marks, or a channel-name sign-off. Return only the spoken script. "
        "Aim for " + str(max(18, int(duration * 1.8))) + " to " + str(int(duration * 2.25)) + " words.\n\n"
        "SOURCE TRANSCRIPT:\n" + transcript[:14000]
    )
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=" + api_key
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.65, "maxOutputTokens": 900}
    }
    request = Request(url, data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError("Gemini Reel script generation failed (HTTP " + str(exc.code) + "): " + detail) from exc
    except URLError as exc:
        raise RuntimeError("Gemini Reel script generation could not reach Google AI: " + str(exc.reason)) from exc
    parts = (((body.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    script = " ".join(str(part.get("text") or "").strip() for part in parts).strip()
    script = script.strip().strip('"').strip()
    words = script.split()
    if len(words) < max(15, int(duration * 0.9)):
        raise RuntimeError("Gemini returned a Reel script that is too short; retry with a new source or duration.")
    if len(words) > int(duration * 2.8):
        raise RuntimeError("Gemini returned a Reel script that is too long; shorten the source or choose a longer duration.")
    return script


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
    script = generate_original_script(transcript, language, args.duration, os.environ.get("GOOGLE_API_KEY", ""))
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
