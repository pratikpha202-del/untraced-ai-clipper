"""Turn a source Reel into an original script and visual-style brief.

The source is used only as a creative reference. No source frames, dialogue,
music, logos, or creator identity are copied into the output.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def probe_duration(source: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    duration = float(result.stdout.strip())
    if duration < 3 or duration > 180:
        raise ValueError("Reference Reel must be between 3 seconds and 3 minutes.")
    return duration


def extract_reference_frames(source: Path, output_dir: Path, count: int = 8) -> list[Path]:
    duration = probe_duration(source)
    output_dir.mkdir(parents=True, exist_ok=True)
    frames: list[Path] = []
    # Evenly spaced samples capture the overall visual language without
    # reproducing the source video as output footage.
    for index in range(count):
        timestamp = min(duration - 0.15, max(0.05, duration * (index + 0.5) / count))
        frame = output_dir / f"reference_{index + 1:02d}.jpg"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-ss", f"{timestamp:.3f}", "-i", str(source), "-frames:v", "1",
             "-vf", "scale='min(768,iw)':-2", "-q:v", "4", str(frame)],
            check=True, capture_output=True, timeout=45,
        )
        if frame.is_file() and frame.stat().st_size > 1000:
            frames.append(frame)
    if len(frames) < 3:
        raise RuntimeError("Could not extract enough reference frames for style analysis.")
    return frames


def transcribe_reference(source: Path) -> tuple[str, str]:
    from faster_whisper import WhisperModel
    model = WhisperModel("tiny", device="cpu", compute_type="int8", cpu_threads=2)
    segments, info = model.transcribe(str(source), beam_size=3, vad_filter=True)
    text = " ".join(segment.text.strip() for segment in segments if segment.text.strip())
    return text[:10000], str(getattr(info, "language", "unknown") or "unknown").lower()


def call_gemini(prompt: str, frames: list[Path], api_key: str) -> dict:
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is missing.")
    parts: list[dict] = [{"text": prompt}]
    for frame in frames:
        parts.append({"inline_data": {
            "mime_type": "image/jpeg",
            "data": base64.b64encode(frame.read_bytes()).decode("ascii"),
        }})
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.55, "responseMimeType": "application/json",
            "maxOutputTokens": 2200,
        },
    }
    request = Request(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent?key=" + api_key,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urlopen(request, timeout=150) as response:
            body = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Gemini reference analysis failed (HTTP {exc.code}): {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Gemini reference analysis network error: {exc.reason}") from exc
    text = "".join(
        str(part.get("text") or "")
        for part in (((body.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    ).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Gemini returned invalid JSON for the reference analysis.") from exc
    required = ("style_guide", "original_script", "shot_plan")
    if any(not data.get(key) for key in required):
        raise RuntimeError("Reference analysis is incomplete: style_guide, original_script and shot_plan are required.")
    if not isinstance(data["shot_plan"], list) or len(data["shot_plan"]) < 3:
        raise RuntimeError("Reference analysis did not return at least three original shots.")
    return data



def _parse_original_pack(text: str, provider: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{provider} returned invalid JSON for reference analysis.") from exc
    required = ("style_guide", "original_script", "shot_plan")
    if any(not data.get(key) for key in required):
        raise RuntimeError(f"{provider} reference analysis is incomplete: style_guide, original_script and shot_plan are required.")
    if not isinstance(data["shot_plan"], list) or len(data["shot_plan"]) < 3:
        raise RuntimeError(f"{provider} did not return at least three original shots.")
    return data


def call_openai_vision(provider: str, prompt: str, frames: list[Path], api_key: str) -> dict:
    """Call a free multimodal fallback using at most three sampled frames."""
    if not api_key:
        raise RuntimeError(f"{provider} API key is missing.")
    if provider == "groq":
        endpoint = "https://api.groq.com/openai/v1/chat/completions"
        model = os.environ.get("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")
    elif provider == "openrouter":
        endpoint = "https://openrouter.ai/api/v1/chat/completions"
        model = os.environ.get("OPENROUTER_VISION_MODEL", "openrouter/free")
        if model != "openrouter/free" and not model.endswith(":free"):
            raise RuntimeError("OpenRouter reference analysis only allows openrouter/free or a model ending in :free.")
    else:
        raise ValueError(f"Unsupported reference-analysis provider: {provider}")

    content: list[dict] = [{"type": "text", "text": prompt}]
    # Groq vision currently accepts up to three images per request. Use the
    # same bounded sample for OpenRouter so fallbacks have comparable context.
    selected_frames = frames if len(frames) <= 3 else [frames[0], frames[len(frames) // 2], frames[-1]]
    for frame in selected_frames:
        encoded = base64.b64encode(frame.read_bytes()).decode("ascii")
        content.append({
            "type": "image_url",
            "image_url": {"url": "data:image/jpeg;base64," + encoded},
        })
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "temperature": 0.35,
        "max_tokens": 2200,
    }
    headers = {"Authorization": "Bearer " + api_key, "Content-Type": "application/json"}
    if provider == "openrouter":
        headers["HTTP-Referer"] = os.environ.get("OPENROUTER_SITE_URL", "https://untraced.ai")
        headers["X-Title"] = "UNTRACED AI STUDIO"
    request = Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urlopen(request, timeout=150) as response:
            body = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"{provider} reference analysis failed (HTTP {exc.code}): {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"{provider} reference analysis network error: {exc.reason}") from exc
    text = str((((body.get("choices") or [{}])[0].get("message") or {}).get("content")) or "").strip()
    return _parse_original_pack(text, provider)


def call_reference_ai_with_fallback(prompt: str, frames: list[Path]) -> tuple[dict, str]:
    """Free-first provider rotation: Groq Vision -> OpenRouter Free -> optional Gemini."""
    providers = []
    if os.environ.get("GROQ_API_KEY"):
        providers.append(("groq", lambda: call_openai_vision("groq", prompt, frames, os.environ["GROQ_API_KEY"])))
    if os.environ.get("OPENROUTER_API_KEY"):
        providers.append(("openrouter", lambda: call_openai_vision("openrouter", prompt, frames, os.environ["OPENROUTER_API_KEY"])))
    # Gemini may incur charges when billing is attached. Keep it disabled by default.
    if os.environ.get("UNTRACED_ALLOW_GEMINI_FREE_TIER") == "1" and os.environ.get("GOOGLE_API_KEY"):
        providers.append(("gemini", lambda: call_gemini(prompt, frames, os.environ["GOOGLE_API_KEY"])))
    if not providers:
        raise RuntimeError(
            "No default free vision provider configured. Add GROQ_API_KEY or OPENROUTER_API_KEY; "
            "Gemini requires UNTRACED_ALLOW_GEMINI_FREE_TIER=1 and a no-billing project."
        )
    failures = []
    for provider, call in providers:
        try:
            result = call()
            result["analysis_provider"] = provider
            return result, provider
        except Exception as exc:
            failures.append(f"{provider}: {str(exc)[:350]}")
    raise RuntimeError("All configured free vision providers failed. " + " | ".join(failures))

def create_reference_reel_pack(source: Path, output: Path, language: str = "auto", duration: int = 30) -> dict:
    if duration not in (15, 30, 60):
        raise ValueError("Output duration must be 15, 30 or 60 seconds.")
    frames = extract_reference_frames(source, output.parent / "reference_frames")
    transcript, detected_language = transcribe_reference(source)
    selected_language = detected_language if language == "auto" else language
    prompt = f"""
You are the creative director for UNTRACED, making original 9:16 short videos.
Analyze the attached sampled frames as a STYLE REFERENCE only. Do not reproduce
the source's exact shots, characters, creator, branding, captions, dialogue,
music, or copyrighted expression. Derive only high-level editing grammar:
visual mood, shot variety, pacing, transition types, camera energy, color,
lighting, and scene density. Create a distinctly original Reel using the
UNTRACED reusable 2D character. The new Reel must use fresh scenes and visuals,
not the source footage. Keep a strong hook in the first sentence and a payoff.
Output language: {selected_language}; target duration: {duration} seconds.
Source transcript is context for topic/meaning only; rewrite it in original
words and do not quote it: {transcript[:6000] or "[No clear speech detected]"}
Return strict JSON with:
- style_guide: concise object with mood, palette, shot_language, pacing,
  transitions, camera_motion, sound_direction, avoid
- original_script: fresh spoken narration in the requested language
- shot_plan: 4-8 objects each with duration_seconds, narration_excerpt,
  original_visual_description, 2d_character_action, camera_motion,
  transition_out
- originality_notes: list of concrete ways the new Reel differs from reference
Do not return markdown fences. Do not claim a finished video was rendered.
"""
    result, analysis_provider = call_reference_ai_with_fallback(prompt, frames)
    result["reference_metadata"] = {
        "duration_seconds": round(probe_duration(source), 2),
        "detected_language": detected_language,
        "requested_language": selected_language,
        "sampled_frame_count": len(frames),
        "analysis_provider": analysis_provider,
        "source_used_as": "style_and_topic_reference_only",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (output.parent / "original_script.txt").write_text(result["original_script"], encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", default="/tmp/reference_reel_pack.json")
    parser.add_argument("--language", default="auto", choices=["auto", "mr", "hi", "en"])
    parser.add_argument("--duration", type=int, default=30, choices=[15, 30, 60])
    args = parser.parse_args()
    result = create_reference_reel_pack(Path(args.source), Path(args.output), args.language, args.duration)
    print(json.dumps({
        "status": "reference_pack_ready",
        "script_words": len(str(result["original_script"]).split()),
        "shots": len(result["shot_plan"]),
        "language": result["reference_metadata"]["requested_language"],
        "output": args.output,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
