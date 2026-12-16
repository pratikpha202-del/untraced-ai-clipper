"""FFmpeg-based slideshow renderer for UNTRACED AI Content Studio."""
from __future__ import annotations

import os
import hashlib
import subprocess
import tempfile
from pathlib import Path

from services.export_validation import validate_video_export
import math
from PIL import Image


_ALLOWED_PRESETS = {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"}


def ffmpeg_encoding_options() -> list[str]:
    """Return safe, tunable H.264 options; default to faster encoding at the same CRF."""
    requested = os.getenv("UNTRACED_FFMPEG_PRESET", "superfast").strip().lower()
    preset = requested if requested in _ALLOWED_PRESETS else "superfast"
    return ["-preset", preset, "-crf", "23", "-threads", "0"]


def build_video_filter(width: int, height: int) -> str:
    """Cover the complete canvas with the scene; crop overflow instead of adding bars."""
    if width <= 0 or height <= 0:
        raise ValueError("Video canvas dimensions must be positive.")
    return (
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps=24,"
        "zoompan=z='1+0.045*(1-cos(2*PI*on/(24*8)))/2':"
        "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s={width}x{height}:fps=24,"
        "vignette=PI/5,format=yuv420p"
    )


def aspect_dimensions(aspect: str) -> tuple[int, int]:
    """Return the full-resolution canvas for a supported social video format."""
    dimensions = {
        "16:9": (1920, 1080),
        "9:16": (1080, 1920),
        "4:5": (1080, 1350),
    }
    try:
        return dimensions[aspect]
    except KeyError as exc:
        raise ValueError("aspect must be '16:9', '9:16', or '4:5'.") from exc



def _apply_untraced_watermark_to_image(image_path: Path) -> None:
    """Burn the standard fixed-position UNTRACED watermark into a rendered still."""
    from PIL import Image, ImageDraw, ImageFont
    with Image.open(image_path) as source:
        frame = source.convert("RGBA")
    width, height = frame.size
    margin = max(18, round(width * 0.035))
    max_width = max(90, round(width * 0.19))
    logo_setting = os.getenv("UNTRACED_LOGO_PATH", "").strip()
    logo_path = Path(logo_setting).expanduser() if logo_setting else None
    if logo_path and logo_path.is_file():
        with Image.open(logo_path) as source:
            logo = source.convert("RGBA")
        if logo.width > max_width:
            logo = logo.resize((max_width, max(1, round(logo.height * max_width / logo.width))), Image.Resampling.LANCZOS)
        logo.putalpha(logo.getchannel("A").point(lambda value: round(value * 0.62)))
        frame.alpha_composite(logo, (width - margin - logo.width, margin))
    else:
        draw = ImageDraw.Draw(frame, "RGBA")
        label = "UNTRACED"
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", max(15, round(width * 0.022)))
        except OSError:
            font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), label, font=font)
        x, y = width - margin - (bbox[2] - bbox[0]), margin
        pad_x, pad_y = max(7, width // 180), max(4, width // 360)
        draw.rounded_rectangle((x-pad_x, y-pad_y, width-margin+pad_x, y+(bbox[3]-bbox[1])+pad_y),
                               radius=max(5, width//180), fill=(5, 8, 18, 105),
                               outline=(218, 170, 82, 125), width=max(1, width//900))
        draw.text((x, y-bbox[1]), label, font=font, fill=(255, 255, 255, 165))
    frame.convert("RGB").save(image_path, quality=95)

def render_slideshow(
    image_paths: list[str],
    narration_path: str,
    output_path: str,
    aspect: str = "16:9",
    seconds_per_image: float | None = None,
    background_music_path: str | None = None,
    subtitle_path: str | None = None,
    scene_durations: list[float] | None = None,
) -> str:
    """Render supplied scene images with narration into an MP4.

    Images are expected to have been exported from Google Flow and imported
    into the project. This function does not automate the Google Flow website.
    """
    if not image_paths:
        raise ValueError("Add at least one Google Flow image.")
    width, height = aspect_dimensions(aspect)
    if seconds_per_image is not None and seconds_per_image <= 0:
        raise ValueError("seconds_per_image must be positive when provided.")
    if scene_durations is not None:
        if len(scene_durations) != len(image_paths):
            raise ValueError("scene_durations must contain exactly one duration per image.")
        if any(not math.isfinite(float(value)) or float(value) <= 0 for value in scene_durations):
            raise ValueError("Every scene duration must be a positive finite number.")

    images = [Path(p).resolve() for p in image_paths]
    audio = Path(narration_path).resolve()
    if not audio.is_file():
        raise FileNotFoundError(f"Narration audio not found: {audio}")
    music = Path(background_music_path).resolve() if background_music_path else None
    subtitles = Path(subtitle_path).resolve() if subtitle_path else None
    if music and not music.is_file():
        raise FileNotFoundError(f"Background music not found: {music}")
    if subtitles and not subtitles.is_file():
        raise FileNotFoundError(f"Subtitle file not found: {subtitles}")
    missing = [str(p) for p in images if not p.is_file()]
    if missing:
        raise FileNotFoundError("Missing scene image(s): " + ", ".join(missing))

    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio),
        ],
        check=True, capture_output=True, text=True,
    )
    audio_duration = float(probe.stdout.strip())
    if audio_duration <= 0:
        raise ValueError("Narration audio has no positive duration.")

    # Hash normalized thumbnails so re-encoded copies of one still do not
    # satisfy the scene-count requirement.
    fingerprints = set()
    for image_path in images:
        try:
            with Image.open(image_path) as source:
                thumb = source.convert("RGB").resize((32, 32), Image.Resampling.BILINEAR)
                fingerprints.add(hashlib.sha256(thumb.tobytes()).hexdigest())
        except Exception as exc:
            raise ValueError("Could not inspect a scene image for visual diversity: " + str(image_path)) from exc
    minimum_unique_scenes = max(3, math.ceil(audio_duration / 7.0))
    if audio_duration >= 30 and len(fingerprints) < minimum_unique_scenes:
        raise ValueError(
            "Scene visual diversity check failed: narration duration "
            + str(round(audio_duration, 1)) + "s requires at least "
            + str(minimum_unique_scenes) + " distinct scene images (about one every 7s); found "
            + str(len(fingerprints)) + ". Refusing to stretch/repeat a single still across the video."
        )

    if scene_durations is not None:
        render_durations = [float(value) for value in scene_durations]
    else:
        per_image = float(seconds_per_image) if seconds_per_image is not None else audio_duration / len(images)
        render_durations = [per_image] * len(images)
    if sum(render_durations) < audio_duration + 1.5:
        render_durations[-1] += audio_duration + 1.5 - sum(render_durations)
    else:
        render_durations[-1] += 1.5

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="untraced_render_") as temp_dir:
        concat_file = Path(temp_dir) / "images.txt"
        lines = []
        branded_images = []
        for index, image in enumerate(images):
            branded = Path(temp_dir) / f"branded_{index:05d}{image.suffix or '.png'}"
            branded.write_bytes(image.read_bytes())
            _apply_untraced_watermark_to_image(branded)
            branded_images.append(branded)
        for index, image in enumerate(branded_images):
            escaped = str(image).replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
            duration = render_durations[index]
            lines.append(f"duration {duration}")
        escaped_last = str(branded_images[-1]).replace("'", "'\\''")
        lines.append(f"file '{escaped_last}'")
        concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        command = [
            "ffmpeg", "-hide_banner", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_file),
            "-i", str(audio),
        ]
        if music:
            command.extend(["-stream_loop", "-1", "-i", str(music)])
        if subtitles:
            command.extend(["-i", str(subtitles)])

        filter_graph = build_video_filter(width, height) + "[outv]"
        if music:
            filter_graph += (
                ";[1:a]asplit=2[voice_raw][voice_sc];"
                "[voice_raw]loudnorm=I=-14:TP=-1.5:LRA=11,apad=pad_dur=1.5[voice];"
                "[2:a]volume=0.0316[music_bed];"
                "[music_bed][voice_sc]sidechaincompress=threshold=0.025:ratio=8:"
                "attack=20:release=400[ducked_music];"
                "[voice][ducked_music]amix=inputs=2:duration=first:"
                "dropout_transition=2:normalize=0[aout]"
            )
        else:
            filter_graph += ";[1:a]loudnorm=I=-14:TP=-1.5:LRA=11,apad=pad_dur=1.5[aout]"
        command.extend(["-filter_complex", filter_graph, "-map", "[outv]"])
        command.extend(["-map", "[aout]"])
        if subtitles:
            subtitle_input_index = 3 if music else 2
            command.extend(["-map", f"{subtitle_input_index}:s:0", "-c:s", "mov_text"])
        command.extend([
            "-c:v", "libx264",
            *ffmpeg_encoding_options(),
            "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(output),
        ])
        subprocess.run(command, check=True, capture_output=True, text=True)

    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError("FFmpeg finished without producing a valid video.")
    validate_video_export(
        str(output),
        expected_width=width,
        expected_height=height,
        require_audio=True,
    )
    return str(output)
