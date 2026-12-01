"""Create vertical Shorts/Reels from a rendered long-form MP4."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path


def _duration(path: str) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        check=True, capture_output=True, text=True,
    )
    return float(result.stdout.strip())





def _format_timestamp(seconds: float) -> str:
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(milliseconds, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def _to_seconds(value: str) -> float:
    hours, minutes, rest = value.split(":")
    seconds, millis = rest.split(",")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000


def clip_srt_content(raw: str, start: float, duration: float) -> str:
    """Trim SRT cues to a clip window and shift timestamps to clip-relative time."""
    blocks = re.split(r"\\n\\s*\\n", raw.strip())
    output_blocks = []
    pattern = re.compile(
        r"(\\d{2}:\\d{2}:\\d{2},\\d{3})\\s*-->\\s*"
        r"(\\d{2}:\\d{2}:\\d{2},\\d{3})"
    )
    for block in blocks:
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        match = pattern.search(lines[1])
        if not match:
            continue
        cue_start, cue_end = map(_to_seconds, match.groups())
        clipped_start = max(cue_start, start)
        clipped_end = min(cue_end, start + duration)
        if clipped_end <= clipped_start:
            continue
        output_blocks.append(
            f"{len(output_blocks) + 1}\\n"
            f"{_format_timestamp(clipped_start - start)} --> "
            f"{_format_timestamp(clipped_end - start)}\\n"
            + "\\n".join(lines[2:])
        )
    return ("\\n\\n".join(output_blocks) + "\\n") if output_blocks else ""


def create_vertical_shorts(video_path: str, output_dir: str, count: int = 2,
                           clip_seconds: int = 40,
                           subtitle_path: str | None = None,
                           start_times: list[float] | None = None) -> list[str]:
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
    max_start = duration - clip_seconds
    if start_times is None:
        starts = [0.0] if count == 1 else [
            max_start * i / (count - 1) for i in range(count)
        ]
    else:
        if len(start_times) != count:
            raise ValueError("start_times length must match count.")
        starts = [float(value) for value in start_times]
        if any(value < 0 or value > max_start for value in starts):
            raise ValueError("A selected clip start is outside the source video.")

    def write_clipped_srt(start: float, target: Path) -> None:
        if not subtitles:
            return
        raw = subtitles.read_text(encoding="utf-8-sig")
        target.write_text(
            clip_srt_content(raw, start, clip_seconds),
            encoding="utf-8",
        )

    paths = []
    for index, start in enumerate(starts, start=1):
        target = output / f"short_{index:02d}.mp4"
        clip_subtitles = output / f"short_{index:02d}.srt"
        if subtitles:
            write_clipped_srt(start, clip_subtitles)
        command = [
            "ffmpeg", "-hide_banner", "-y", "-ss", f"{start:.3f}",
            "-i", str(source), "-t", str(clip_seconds),
        ]
        if subtitles:
            command.extend(["-i", str(clip_subtitles)])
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
