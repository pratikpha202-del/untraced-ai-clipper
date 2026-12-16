"""CPU-only source Reel repurposing into a clean 9:16 review MP4."""
from __future__ import annotations

import subprocess
from pathlib import Path


def probe_duration(source: str) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("Could not read source video duration.") from exc
    if duration < 3 or duration > 180:
        raise ValueError("Source Reel must be between 3 seconds and 3 minutes.")
    return duration


def create_reel_output(
    source: str, output: str, max_duration: int | None = None, narration_audio: str | None = None
) -> str:
    src = Path(source).resolve()
    dst = Path(output).resolve()
    if not src.is_file() or src.stat().st_size <= 0:
        raise FileNotFoundError("Source video is missing or empty.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    source_duration = probe_duration(str(src))
    if max_duration is not None and max_duration not in (15, 30, 60, 180):
        raise ValueError("Maximum output duration must be 15, 30, 60, or 180 seconds.")
    output_duration = min(source_duration, float(max_duration)) if max_duration else source_duration
    # Preserve the complete source frame: blurred fill avoids cutting off people,
    # captions, or action in landscape/square source Reels.
    video_filter = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=24:12[blur];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fit];"
        "[blur][fit]overlay=(W-w)/2:(H-h)/2,"
        "setsar=1,fps=30,format=yuv420p[v]"
    )
    command = ["ffmpeg", "-hide_banner", "-y", "-i", str(src)]
    if narration_audio:
        narration = Path(narration_audio).resolve()
        if not narration.is_file() or narration.stat().st_size <= 0:
            raise FileNotFoundError("AI Reel narration audio is missing or empty.")
        command.extend(["-i", str(narration)])
        # Use source visuals only; never reuse source speech/audio in AI-voice mode.
        command.extend([
            "-filter_complex", video_filter, "-map", "[v]", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-af", "apad", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
            "-movflags", "+faststart", "-t", f"{output_duration:g}", str(dst),
        ])
    else:
        command.extend([
            "-filter_complex", video_filter, "-map", "[v]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
            "-movflags", "+faststart", "-t", f"{output_duration:g}", str(dst),
        ])
    subprocess.run(command, check=True, capture_output=True, text=True, timeout=900)
    if not dst.is_file() or dst.stat().st_size < 1024:
        raise RuntimeError("FFmpeg did not create a valid Reel MP4.")
    return str(dst)
