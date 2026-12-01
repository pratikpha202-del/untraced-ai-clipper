"""Create separate Facebook suspense teasers with an end-card CTA."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


def _duration(path: str) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        check=True, capture_output=True, text=True,
    )
    return float(result.stdout.strip())


def _make_cta_card(path: Path) -> None:
    """Create a transparent vertical end card; only UNTRACED is used as branding."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("Pillow is required to create the Facebook teaser end card.") from exc

    card = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle((64, 1450, 1016, 1845), radius=38,
                           fill=(8, 8, 12, 225), outline=(190, 155, 80, 255), width=3)
    font_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    def load_font(size: int):
        for candidate in font_candidates:
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
        return ImageFont.load_default()

    title = "WATCH THE FULL STORY"
    subtitle = "ON YOUTUBE"
    brand = "UNTRACED"
    for text, y, font in (
        (title, 1510, load_font(54)),
        (subtitle, 1590, load_font(48)),
        (brand, 1705, load_font(62)),
    ):
        bounds = draw.textbbox((0, 0), text, font=font)
        x = (1080 - (bounds[2] - bounds[0])) // 2
        draw.text((x, y), text, font=font, fill=(255, 255, 255, 255))
    card.save(path, format="PNG")


def create_facebook_teasers(
    video_path: str,
    output_dir: str,
    count: int = 3,
    clip_seconds: int = 25,
    start_times: list[float] | None = None,
) -> list[str]:
    """Render separate 9:16 suspense teasers ending with a YouTube CTA card."""
    if not 1 <= count <= 5:
        raise ValueError("Facebook teaser count must be between 1 and 5.")
    if not 20 <= clip_seconds <= 40:
        raise ValueError("Facebook teaser length must be between 20 and 40 seconds.")

    source = Path(video_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Long-form video not found: {source}")
    duration = _duration(str(source))
    if duration < clip_seconds:
        raise ValueError("The source video is shorter than the requested Facebook teaser.")

    max_start = duration - clip_seconds
    if start_times is None:
        starts = [max_start * i / max(1, count - 1) for i in range(count)]
    else:
        if len(start_times) != count:
            raise ValueError("start_times length must match Facebook teaser count.")
        starts = [float(value) for value in start_times]
        if any(value < 0 or value > max_start for value in starts):
            raise ValueError("A Facebook teaser start is outside the source video.")

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    results: list[str] = []
    with tempfile.TemporaryDirectory(prefix="untraced_fb_cta_") as temp_dir:
        card_path = Path(temp_dir) / "facebook_youtube_cta.png"
        _make_cta_card(card_path)
        for index, start in enumerate(starts, start=1):
            target = output / f"facebook_teaser_{index:02d}.mp4"
            command = [
                "ffmpeg", "-hide_banner", "-y", "-ss", f"{start:.3f}",
                "-i", str(source), "-t", str(clip_seconds),
                "-loop", "1", "-i", str(card_path),
                "-filter_complex",
                "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,fps=30[base];"
                f"[base][1:v]overlay=0:0:enable='between(t,{max(0, clip_seconds - 4)},"
                f"{clip_seconds})'[v]",
                "-map", "[v]", "-map", "0:a:0",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-c:a", "aac", "-b:a", "160k", "-t", str(clip_seconds),
                "-movflags", "+faststart", str(target),
            ]
            subprocess.run(command, check=True, capture_output=True, text=True)
            if not target.is_file() or target.stat().st_size == 0:
                raise RuntimeError(f"FFmpeg did not create {target.name}.")
            results.append(str(target))
    return results
