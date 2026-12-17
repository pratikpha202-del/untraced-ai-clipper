"""Multi-speaker frame compositor for source Reel replacement.

Consumes identity-bound per-speaker masks and transparent animated RGBA rig
frames. The source speaker regions are inpainted once using the union mask,
then each distinct character layer is composited in deterministic z-order.
All source audio streams are retained. Detection, tracking, pose animation and
lip-sync must be supplied upstream; this module does not invent them.
"""
from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable, Mapping

from PIL import Image, ImageChops

from services.reel_multi_speaker import validate_multi_speaker_scene


def _probe_duration(source: Path) -> float:
    """Read source container duration for exact-duration final muxing."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
            check=True, capture_output=True, text=True, timeout=30,
        )
        duration = float(result.stdout.strip())
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError, OSError) as exc:
        raise MultiSpeakerCompositorError(f"Could not read source Reel duration: {exc}") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise MultiSpeakerCompositorError("Source Reel has an invalid duration.")
    return duration


def _verify_output_duration(source_duration: float, output_duration: float) -> None:
    """Reject output whose measured duration materially differs from its source."""
    tolerance = max(0.08, 1.0 / 30.0)
    if not math.isfinite(output_duration) or abs(source_duration - output_duration) > tolerance:
        raise MultiSpeakerCompositorError(
            f"Rendered Reel duration mismatch: source={source_duration:.3f}s, output={output_duration:.3f}s."
        )


class MultiSpeakerCompositorError(RuntimeError):
    """Invalid multi-speaker render inputs."""


def _run(command: list[str], timeout: int = 900) -> None:
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=timeout)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc))[-2000:]
        raise MultiSpeakerCompositorError(f"Multi-speaker render failed: {detail}") from exc


def composite_multi_speaker_frame(
    source_frame: Image.Image,
    speaker_layers: Iterable[tuple[Image.Image, Image.Image]],
    *,
    inpaint_radius: int = 5,
) -> Image.Image:
    """Inpaint the union of speaker masks, then overlay each full-canvas RGBA rig.

    Each pair is (white-on-speaker L/RGB mask, transparent RGBA character).
    Layer order is the order supplied by the validated speaker assignments.
    """
    layers = list(speaker_layers)
    if not layers:
        raise MultiSpeakerCompositorError("At least one speaker layer is required.")

    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise MultiSpeakerCompositorError("Install numpy and opencv-python-headless.") from exc

    frame = source_frame.convert("RGB")
    size = frame.size
    union = Image.new("L", size, 0)
    for mask_image, character_image in layers:
        mask = mask_image.convert("L")
        character = character_image.convert("RGBA")
        if mask.size != size or character.size != size:
            raise MultiSpeakerCompositorError("Every speaker mask and rig frame must match source dimensions.")
        union = ImageChops.lighter(union, mask)

    mask_values = np.asarray(union)
    coverage = int((mask_values > 127).sum()) / float(mask_values.size)
    if coverage <= 0 or coverage > 0.70:
        raise MultiSpeakerCompositorError(f"Unsafe union speaker-mask coverage: {coverage:.1%}.")
    source_bgr = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR)
    binary = (mask_values > 127).astype("uint8") * 255
    restored = cv2.inpaint(source_bgr, binary, float(inpaint_radius), cv2.INPAINT_TELEA)
    background = Image.fromarray(cv2.cvtColor(restored, cv2.COLOR_BGR2RGB))
    for _, character_image in layers:
        character = character_image.convert("RGBA")
        background.paste(character, (0, 0), character.getchannel("A"))
    return background


def compose_multi_speaker_replacement(
    source: str,
    output: str,
    assignments: Iterable[Mapping],
    *,
    fps: int = 30,
    inpaint_radius: int = 5,
) -> dict:
    """Render a source Reel with one independent 2D rig layer per main speaker."""
    items = list(assignments)
    if not 1 <= int(fps) <= 60 or not 1 <= int(inpaint_radius) <= 20:
        raise MultiSpeakerCompositorError("fps must be 1..60 and inpaint_radius 1..20.")
    src = Path(source).expanduser().resolve()
    dst = Path(output).expanduser().resolve()
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError("Source Reel is missing or empty.")
    dst.parent.mkdir(parents=True, exist_ok=True)

    source_duration = _probe_duration(src)
    with tempfile.TemporaryDirectory(prefix="untraced-multi-speaker-") as temporary:
        root = Path(temporary)
        frames = root / "frames"
        frames.mkdir()
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
              "-vf", f"fps={int(fps)}", str(frames / "frame_%06d.png")])
        source_frames = sorted(frames.glob("frame_*.png"))
        if not source_frames:
            raise MultiSpeakerCompositorError("No source frames could be decoded.")
        expected_frames = max(len(source_frames), int(math.ceil(source_duration * int(fps) - 1e-9)))
        validation = validate_multi_speaker_scene(
            items, fps=int(fps), frame_count=len(source_frames)
        )
        rendered = 0
        for index, frame_path in enumerate(source_frames, start=1):
            with Image.open(frame_path) as opened:
                opened.load()
                source_frame = opened.convert("RGB")
            layers = []
            for assignment in validation["assignments"]:
                mask_path = Path(assignment["mask_dir"]) / f"frame_{index:06d}.png"
                rig_path = Path(assignment["character_frames_dir"]) / f"frame_{index:06d}.png"
                with Image.open(mask_path) as opened:
                    opened.load()
                    mask = opened.convert("L")
                with Image.open(rig_path) as opened:
                    opened.load()
                    rig = opened.convert("RGBA")
                layers.append((mask, rig))
            rendered_frame = composite_multi_speaker_frame(
                source_frame, layers, inpaint_radius=int(inpaint_radius)
            )
            rendered_frame.save(frame_path, format="PNG")
            rendered += 1

        # Keep the last fully composited frame for any CFR rounding remainder;
        # final mux is trimmed to the exact source duration.
        if expected_frames > len(source_frames):
            last_frame = source_frames[-1]
            for index in range(len(source_frames) + 1, expected_frames + 1):
                (frames / f"frame_{index:06d}.png").write_bytes(last_frame.read_bytes())

        silent_video = root / "replacement_silent.mp4"
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
              "-framerate", str(int(fps)), "-i", str(frames / "frame_%06d.png"),
              "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
              "-pix_fmt", "yuv420p", str(silent_video)])
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
              "-i", str(silent_video), "-i", str(src), "-map", "0:v:0",
              "-map", "1:a?", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
              "-map_metadata", "1", "-t", f"{source_duration:.6f}", "-movflags", "+faststart", str(dst)])
    if not dst.is_file() or dst.stat().st_size < 1024:
        raise MultiSpeakerCompositorError("Multi-speaker compositor produced no valid MP4.")
    _verify_output_duration(source_duration, _probe_duration(dst))
    return {
        "output": str(dst),
        "speaker_count": validation["speaker_count"],
        "frame_count": rendered,
        "fps": int(fps),
        "simultaneous_speech": validation["simultaneous_speech"],
        "audio_policy": "preserve_all_source_audio_streams",
        "rig_policy": "one_distinct_2d_rig_per_main_speaker",
    }
