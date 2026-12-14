"""Independent CPU renderer for News/Deep commentary projects."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Iterable

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
ALLOWED_ASPECTS = {"9:16", "16:9", "4:5"}


def build_news_description(topic: str, script: str, sources: list[dict]) -> str:
    clean_topic = re.sub(r"\s+", " ", str(topic or "UNTRACED News")).strip()
    clean_script = re.sub(r"\s+", " ", str(script or "")).strip()
    lines = [clean_topic, "", clean_script[:700], "", "Sources & image credits:"]
    for index, source in enumerate(sources, 1):
        credit = re.sub(r"[\r\n]+", " ", str(source.get("credit") or "Source credit unavailable")).strip()
        post_url = str(source.get("post_url") or source.get("source_url") or "").strip()
        title = re.sub(r"[\r\n]+", " ", str(source.get("title") or "")).strip()
        if post_url.startswith("https://") and credit:
            lines.append(f"{index}. {credit}" + (f" — {title}" if title else ""))
            lines.append(post_url)
    lines.extend(["", "Video: UNTRACED News", "Source links are provided for attribution and verification."])
    return "\n".join(lines).strip() + "\n"


class NewsRenderError(ValueError):
    """Raised when a News render request is incomplete or unsafe."""


def validate_news_sources(sources: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    validated = []
    for index, item in enumerate(sources):
        if not isinstance(item, dict):
            raise NewsRenderError(f"News source {index + 1} must be an object.")
        path = str(item.get("path") or "").strip()
        source_url = str(item.get("source_url") or "").strip()
        rights = str(item.get("rights") or "").strip().lower()
        if not path:
            raise NewsRenderError(f"News visual {index + 1} requires a local path.")
        if not source_url and str(item.get("rights") or "").strip().lower() != "owned":
            raise NewsRenderError(f"News source {index + 1} requires a source_url unless it is an original owned visual.")
        if rights == "editorial_reporting":
            if (item.get("editorial_basis") != "india_current_events_reporting_review_required"
                    or not str(item.get("credit") or "").strip()
                    or not str(item.get("post_url") or "").startswith("https://")):
                raise NewsRenderError(f"News source {index + 1} editorial-reporting entry requires a declared basis, visible credit, and original post URL.")
        elif rights not in {"owned", "licensed", "public_domain", "written_permission"}:
            raise NewsRenderError(f"News source {index + 1} has no verified reuse permission; refusing to render it.")
        media = Path(path)
        if media.suffix.lower() not in IMAGE_SUFFIXES | VIDEO_SUFFIXES:
            raise NewsRenderError(f"Unsupported News visual format: {media.suffix}")
        if not media.is_file():
            raise NewsRenderError(f"News visual file is missing: {path}")
        validated.append({**item, "path": str(media.resolve()), "rights": rights})
    if not validated:
        raise NewsRenderError("At least one verified News visual is required.")
    return validated


def _probe_duration(audio_path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
        check=True, capture_output=True, text=True,
    )
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError) as exc:
        raise NewsRenderError("Could not read Marathi narration duration.") from exc
    if duration <= 0:
        raise NewsRenderError("Marathi narration must have a positive duration.")
    return duration


def render_news_video(
    sources: Iterable[dict[str, Any]],
    narration_path: str | Path,
    subtitle_path: str | Path | None,
    output_path: str | Path,
    *,
    aspect: str = "9:16",
    presenter_path: str | Path | None = None,
    presenter_frames_dir: str | Path | None = None,
    scorecard_path: str | Path | None = None,
    background_music_path: str | Path | None = None,
    crowd_audio_path: str | Path | None = None,
) -> dict[str, Any]:
    """Render visuals and narration. Burned-in subtitles are intentionally disabled."""
    if aspect not in ALLOWED_ASPECTS:
        raise NewsRenderError("News aspect must be 9:16, 16:9 or 4:5.")
    media = validate_news_sources(sources)
    narration = Path(narration_path).resolve()
    output = Path(output_path).resolve()
    if not narration.is_file() or narration.stat().st_size <= 44:
        raise NewsRenderError("Approved Marathi narration audio is missing or empty.")
    presenter = Path(presenter_path).resolve() if presenter_path else None
    presenter_frames = Path(presenter_frames_dir).resolve() if presenter_frames_dir else None
    scorecard = Path(scorecard_path).resolve() if scorecard_path else None
    music = Path(background_music_path).resolve() if background_music_path else None
    crowd = Path(crowd_audio_path).resolve() if crowd_audio_path else None
    if presenter is not None and (not presenter.is_file() or presenter.suffix.lower() != ".png"):
        raise NewsRenderError("Presenter overlay must be an existing transparent PNG asset.")
    if presenter_frames is not None and (not presenter_frames.is_dir() or not list(presenter_frames.glob("frame*.png"))):
        raise NewsRenderError("Presenter animation requires a directory of transparent PNG frames.")
    if presenter is not None and presenter_frames is not None:
        raise NewsRenderError("Use either a static presenter PNG or an animated presenter frame sequence, not both.")
    if scorecard is not None and not scorecard.is_file():
        raise NewsRenderError("Scorecard graphic is missing.")
    if music is not None and not music.is_file():
        raise NewsRenderError("Background music file is missing.")
    if crowd is not None and not crowd.is_file():
        raise NewsRenderError("Stadium crowd audio file is missing.")

    duration = _probe_duration(narration)
    dimensions = {"9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350)}
    width, height = dimensions[aspect]
    segment = duration / len(media)
    command = ["ffmpeg", "-hide_banner", "-y"]
    filters, video_labels = [], []
    for index, item in enumerate(media):
        source = Path(item["path"])
        if source.suffix.lower() in IMAGE_SUFFIXES:
            command += ["-loop", "1", "-framerate", "30", "-t", f"{segment:.4f}", "-i", str(source)]
            filters.append(
                f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},zoompan=z='min(zoom+0.0005,1.08)':d=1:"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps=30,"
                f"trim=duration={segment:.4f},setpts=PTS-STARTPTS,setsar=1[v{index}]"
            )
        else:
            command += ["-stream_loop", "-1", "-t", f"{segment:.4f}", "-i", str(source)]
            filters.append(
                f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},fps=30,trim=duration={segment:.4f},"
                f"setpts=PTS-STARTPTS,setsar=1[v{index}]"
            )
        video_labels.append(f"[v{index}]")
    filters.append("".join(video_labels) + f"concat=n={len(media)}:v=1:a=0[base]")
    current, next_input = "base", len(media)
    if presenter is not None or presenter_frames is not None:
        if presenter_frames is not None:
            command += ["-framerate", "30", "-start_number", "1", "-i", str(presenter_frames / "frame%05d.png")]
        else:
            command += ["-loop", "1", "-i", str(presenter)]
        filters.append(
            f"[{next_input}:v]scale=-2:{int(height * 0.48)},format=rgba,"
            f"colorchannelmixer=aa=0.98[avatar];[{current}][avatar]"
            "overlay=x=W-w-40:y=H-h-30:shortest=1[with_avatar]"
        )
        current, next_input = "with_avatar", next_input + 1
    if scorecard is not None:
        command += ["-loop", "1", "-i", str(scorecard)]
        filters.append(
            f"[{next_input}:v]scale={int(width * 0.72)}:-1,format=rgba[scorecard];"
            f"[{current}][scorecard]overlay=x=(W-w)/2:y=H-h-90:shortest=1[with_scorecard]"
        )
        current, next_input = "with_scorecard", next_input + 1
    narration_input = next_input
    command += ["-i", str(narration)]
    audio_inputs = [f"[{narration_input}:a]"]
    audio_filters = [f"[{narration_input}:a]volume=1.0[voice]"]
    audio_labels = ["[voice]"]
    audio_index = narration_input + 1
    if music is not None:
        command += ["-stream_loop", "-1", "-i", str(music)]
        audio_filters.append(f"[{audio_index}:a]volume=0.13[music]")
        audio_labels.append("[music]")
        audio_index += 1
    if crowd is not None:
        command += ["-stream_loop", "-1", "-i", str(crowd)]
        audio_filters.append(f"[{audio_index}:a]volume=0.10[crowd]")
        audio_labels.append("[crowd]")
    if len(audio_labels) > 1:
        audio_filters.append("".join(audio_labels) + f"amix=inputs={len(audio_labels)}:duration=first:dropout_transition=2[aout]")
        filters.extend(audio_filters)
        audio_label = "[aout]"
    else:
        audio_label = f"{narration_input}:a:0"
    command += [
        "-filter_complex", ";".join(filters), "-map", f"[{current}]", "-map", audio_label,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "192k",
        "-t", f"{duration:.4f}", "-movflags", "+faststart", str(output),
    ]
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(command, check=True, capture_output=True, text=True)
    if not output.is_file() or output.stat().st_size <= 1024:
        raise NewsRenderError("FFmpeg did not produce a valid News MP4.")
    return {
        "ok": True, "renderer": "news_cpu_ffmpeg", "aspect": aspect,
        "duration_seconds": round(duration, 2), "source_count": len(media),
        "presenter_overlay": bool(presenter or presenter_frames),
        "presenter_lip_sync": bool(presenter_frames),
        "burned_in_subtitles": False, "scorecard_overlay": bool(scorecard),
        "background_music": bool(music), "stadium_crowd_audio": bool(crowd), "source_credits_burned_in": False,
        "output_path": str(output),
        "source_manifest": [
            {key: item.get(key) for key in ("source_url", "post_url", "rights", "editorial_basis", "credit", "path")}
            for item in media
        ],
    }
