"""Create vertical Shorts/Reels from a rendered long-form MP4."""
from __future__ import annotations

import subprocess
from pathlib import Path


def _duration(path: str) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        check=True, capture_output=True, text=True,
    )
    return float(result.stdout.strip())


def create_vertical_shorts(video_path: str, output_dir: str, count: int = 2,
                           clip_seconds: int = 40,
                           subtitle_path: str | None = None) -> list[str]:
    if not 1 <= count <= 5:
        raise ValueError("count must be between 1 and 5.")
    if not 20 <= clip_seconds <= 60:
        raise ValueError("clip_seconds must be between 20 and 60.")
    source = Path(video_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Long-form video not found: {source}")

    duration = _duration(str(source))
    if duration < clip_seconds:
        raise ValueError("The source video is shorter than the requested Short.")
    subtitles = Path(subtitle_path).resolve() if subtitle_path else None
    if subtitles and not subtitles.is_file():
        raise FileNotFoundError(f"Subtitle file not found: {subtitles}")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    # Spread clip windows across the video. These are reliable draft cuts,
    # not semantic highlight detection; a later transcript ranker can replace them.
    max_start = duration - clip_seconds
    starts = [0.0] if count == 1 else [
        max_start * i / (count - 1) for i in range(count)
    ]
    paths = []
    for index, start in enumerate(starts, start=1):
        target = output / f"short_{index:02d}.mp4"
        command = [
            "ffmpeg", "-hide_banner", "-y", "-ss", f"{start:.3f}",
            "-i", str(source), "-t", str(clip_seconds),
        ]
        if subtitles:
            command.extend(["-i", str(subtitles)])
        command.extend([
            "-vf",
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,fps=30,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-c:a", "aac", "-b:a", "160k",
        ])
        if subtitles:
            command.extend(["-map", "0:v:0", "-map", "0:a:0", "-map", "1:s:0",
                            "-c:s", "mov_text"])
        command.extend(["-movflags", "+faststart", str(target)])
        subprocess.run(command, check=True, capture_output=True, text=True)
        if not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError(f"FFmpeg did not create {target.name}.")
        paths.append(str(target))
    return paths
