"""Frame-accurate speaker replacement compositor for source Reels.

This stage deliberately changes only the detected speaker region. It keeps every
other source pixel, shot, background, camera move and source audio track intact.
A preceding detector/animator must provide one binary speaker mask and one
transparent character frame for each decoded source frame.
"""
from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path

from PIL import Image


class SpeakerReplacementError(RuntimeError):
    """Invalid or incomplete speaker-replacement inputs."""


def _run(command: list[str], *, timeout: int = 900) -> None:
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=timeout)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc))[-2000:]
        raise SpeakerReplacementError(f"Speaker replacement command failed: {detail}") from exc


def _probe_duration(source: Path) -> float:
    """Read the source container duration so the replacement cannot shorten the Reel."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
            check=True, capture_output=True, text=True, timeout=30,
        )
        duration = float(result.stdout.strip())
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError, OSError) as exc:
        raise SpeakerReplacementError(f"Could not read source Reel duration: {exc}") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise SpeakerReplacementError("Source Reel has an invalid duration.")
    return duration


def _verify_output_duration(source_duration: float, output_duration: float) -> None:
    """Reject output whose measured duration materially differs from its source."""
    tolerance = max(0.08, 1.0 / 30.0)
    if not math.isfinite(output_duration) or abs(source_duration - output_duration) > tolerance:
        raise SpeakerReplacementError(
            f"Rendered Reel duration mismatch: source={source_duration:.3f}s, output={output_duration:.3f}s."
        )


def _frame_path(folder: Path, index: int) -> Path:
    return folder / f"frame_{index:06d}.png"


def _load_rgb(path: Path, size: tuple[int, int]) -> Image.Image:
    with Image.open(path) as image:
        image.load()
        if image.size != size:
            raise SpeakerReplacementError(
                f"{path.name} dimensions {image.size} do not match source frame {size}."
            )
        return image.convert("RGB")


def _inpaint_speaker(frame: Image.Image, mask: Image.Image, radius: int) -> Image.Image:
    try:
        import numpy as np
        import cv2
    except ImportError as exc:
        raise SpeakerReplacementError(
            "Speaker replacement requires numpy and opencv-python-headless."
        ) from exc
    mask_l = mask.convert("L")
    values = np.asarray(mask_l)
    if int((values > 127).sum()) == 0:
        raise SpeakerReplacementError("Speaker mask is empty; refusing to silently keep the original speaker.")
    if int((values > 127).sum()) > int(values.size * 0.70):
        raise SpeakerReplacementError("Speaker mask covers over 70% of the frame; refusing unsafe inpainting.")
    source = cv2.cvtColor(np.asarray(frame.convert("RGB")), cv2.COLOR_RGB2BGR)
    binary = (values > 127).astype("uint8") * 255
    restored = cv2.inpaint(source, binary, float(radius), cv2.INPAINT_TELEA)
    return Image.fromarray(cv2.cvtColor(restored, cv2.COLOR_BGR2RGB))


def compose_speaker_replacement(
    source: str,
    output: str,
    speaker_masks_dir: str,
    character_frames_dir: str,
    *,
    fps: int = 30,
    inpaint_radius: int = 5,
) -> str:
    """Replace only the masked speaker, preserving source visuals outside the mask and source audio.

    Inputs are frame_000001.png ... frame_NNNNNN.png in both directories.
    Masks are white on the speaker and black elsewhere. Character frames are
    full-canvas transparent RGBA images, already pose-animated and lip-synced.
    """
    src = Path(source).expanduser().resolve()
    dst = Path(output).expanduser().resolve()
    masks = Path(speaker_masks_dir).expanduser().resolve()
    characters = Path(character_frames_dir).expanduser().resolve()
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError("Source Reel is missing or empty.")
    if not masks.is_dir() or not characters.is_dir():
        raise SpeakerReplacementError("Speaker masks and animated character-frame folders are required.")
    if not 1 <= int(fps) <= 60 or not 1 <= int(inpaint_radius) <= 20:
        raise SpeakerReplacementError("fps must be 1..60 and inpaint_radius must be 1..20.")
    dst.parent.mkdir(parents=True, exist_ok=True)

    source_duration = _probe_duration(src)
    with tempfile.TemporaryDirectory(prefix="untraced-speaker-") as temporary:
        root = Path(temporary)
        frames = root / "frames"
        frames.mkdir()
        _run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
            "-vf", f"fps={int(fps)}", str(frames / "frame_%06d.png"),
        ])
        source_frames = sorted(frames.glob("frame_*.png"))
        if not source_frames:
            raise SpeakerReplacementError("No source frames could be decoded.")
        expected_frames = max(len(source_frames), int(math.ceil(source_duration * int(fps) - 1e-9)))
        for index, frame_path in enumerate(source_frames, start=1):
            mask_path = _frame_path(masks, index)
            character_path = _frame_path(characters, index)
            if not mask_path.is_file() or not character_path.is_file():
                raise SpeakerReplacementError(
                    f"Frame {index} is missing its speaker mask or animated character frame."
                )
            with Image.open(frame_path) as opened:
                opened.load()
                original = opened.convert("RGB")
            mask = _load_rgb(mask_path, original.size).convert("L")
            background = _inpaint_speaker(original, mask, int(inpaint_radius))
            with Image.open(character_path) as opened:
                opened.load()
                character = opened.convert("RGBA")
            if character.size != original.size:
                raise SpeakerReplacementError(
                    f"{character_path.name} dimensions {character.size} do not match source frame {original.size}."
                )
            background.paste(character, (0, 0), character.getchannel("A"))
            background.save(frame_path, format="PNG")

        # If CFR sampling rounded down, extend only the final already-composited
        # frame. The final mux is trimmed to the exact source container duration.
        if expected_frames > len(source_frames):
            last_frame = source_frames[-1]
            for index in range(len(source_frames) + 1, expected_frames + 1):
                _frame_path(frames, index).write_bytes(last_frame.read_bytes())

        silent_video = root / "replacement_silent.mp4"
        _run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", str(int(fps)), "-i", str(frames / "frame_%06d.png"),
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", str(silent_video),
        ])
        # Keep the original source audio stream(s), including music and SFX.
        _run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(silent_video), "-i", str(src),
            "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy", "-c:a", "aac",
            "-b:a", "192k", "-map_metadata", "1", "-t",
            f"{source_duration:.6f}", "-movflags", "+faststart", str(dst),
        ])
    if not dst.is_file() or dst.stat().st_size < 1024:
        raise SpeakerReplacementError("Speaker replacement did not produce a valid MP4.")
    _verify_output_duration(source_duration, _probe_duration(dst))
    return str(dst)
