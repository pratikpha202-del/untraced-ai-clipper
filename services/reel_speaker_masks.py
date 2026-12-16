"""Generate frame-aligned foreground masks for single-presenter source Reels.

Frames are extracted by FFmpeg with the exact same fps filter and numbering
convention as the speaker compositor. This avoids OpenCV stride rounding and
timestamp drift on non-integer source frame rates. This remains a
single-prominent-person segmentation fallback, not active-speaker diarization.
"""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path


class SpeakerMaskError(RuntimeError):
    pass


def build_frame_extraction_command(source: str, frame_pattern: str, fps: int) -> list[str]:
    """Build the same deterministic FFmpeg extraction command as the compositor."""
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-vf", f"fps={int(fps)}", str(frame_pattern)]


def _run(command: list[str]) -> None:
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=900)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc))[-2000:]
        raise SpeakerMaskError(f"Frame extraction failed: {detail}") from exc


def generate_speaker_masks(
    source: str,
    output_dir: str,
    *,
    fps: int = 30,
    threshold: float = 0.65,
    model_selection: int = 1,
) -> dict:
    src = Path(source).expanduser().resolve()
    out = Path(output_dir).expanduser().resolve()
    if not 1 <= fps <= 60 or not 0.1 <= threshold <= 0.95 or model_selection not in (0, 1):
        raise ValueError("Invalid fps, segmentation threshold, or model selection.")
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError("Source video is missing or empty.")
    try:
        import cv2
        import mediapipe as mp
    except ImportError as exc:
        raise SpeakerMaskError(
            "Install opencv-python-headless, numpy and mediapipe to generate CPU speaker masks."
        ) from exc

    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("frame_*.png"):
        old.unlink()

    with tempfile.TemporaryDirectory(prefix="untraced-mask-frames-") as temporary:
        frame_dir = Path(temporary)
        _run(build_frame_extraction_command(
            str(src), str(frame_dir / "frame_%06d.png"), fps
        ))
        source_frames = sorted(frame_dir.glob("frame_*.png"))
        if not source_frames:
            raise SpeakerMaskError("No source frames could be decoded for mask generation.")

        saved = 0
        ratios: list[float] = []
        with mp.solutions.selfie_segmentation.SelfieSegmentation(
            model_selection=model_selection
        ) as segmenter:
            for frame_path in source_frames:
                frame = cv2.imread(str(frame_path), cv2.IMREAD_COLOR)
                if frame is None:
                    raise SpeakerMaskError(f"Could not read extracted frame {frame_path.name}.")
                height, width = frame.shape[:2]
                if width <= 0 or height <= 0:
                    raise SpeakerMaskError(f"Extracted frame {frame_path.name} has invalid dimensions.")
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                result = segmenter.process(rgb)
                if result.segmentation_mask is None:
                    raise SpeakerMaskError(f"{frame_path.name} returned no segmentation mask.")
                probability = cv2.resize(
                    result.segmentation_mask, (width, height), interpolation=cv2.INTER_LINEAR
                )
                binary = (probability >= threshold).astype("uint8") * 255
                binary = cv2.medianBlur(binary, 5)
                ratio = float(cv2.countNonZero(binary)) / float(width * height)
                if ratio < 0.005 or ratio > 0.70:
                    raise SpeakerMaskError(
                        f"{frame_path.name}: implausible foreground coverage {ratio:.1%}; "
                        "refusing unsafe replacement."
                    )
                saved += 1
                ratios.append(ratio)
                destination = out / frame_path.name
                if not cv2.imwrite(str(destination), binary):
                    raise SpeakerMaskError(f"Could not save mask {destination.name}.")

    return {
        "mask_dir": str(out),
        "frame_count": saved,
        "fps": fps,
        "mean_foreground_ratio": sum(ratios) / len(ratios),
        "frame_alignment": "ffmpeg_fps_filter_shared_with_compositor",
        "mode": "mediapipe_single_prominent_person",
        "warning": "Single prominent person only; verify this is the speaking person before replacement.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--threshold", type=float, default=0.65)
    args = parser.parse_args()
    print(generate_speaker_masks(
        args.source, args.output_dir, fps=args.fps, threshold=args.threshold
    ))


if __name__ == "__main__":
    main()
