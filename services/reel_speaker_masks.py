"""Generate per-frame foreground masks for single-presenter source Reels.

Uses MediaPipe Selfie Segmentation on CPU. It is intended for clips with one
prominent on-camera speaker; it is not multi-person diarization and must not be
used when multiple people overlap or the speaker is off-camera.
"""
from __future__ import annotations

import argparse
from pathlib import Path

class SpeakerMaskError(RuntimeError):
    pass


def generate_speaker_masks(source: str, output_dir: str, *, fps: int = 30,
                           threshold: float = 0.65, model_selection: int = 1) -> dict:
    src = Path(source).expanduser().resolve()
    out = Path(output_dir).expanduser().resolve()
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError("Source video is missing or empty.")
    if not 1 <= fps <= 60 or not 0.1 <= threshold <= 0.95 or model_selection not in (0, 1):
        raise ValueError("Invalid fps, segmentation threshold, or model selection.")
    try:
        import cv2
        import mediapipe as mp
        import numpy as np
    except ImportError as exc:
        raise SpeakerMaskError("Install opencv-python-headless, numpy and mediapipe to generate CPU speaker masks.") from exc
    out.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(str(src))
    if not capture.isOpened():
        raise SpeakerMaskError("Could not open source video.")
    source_fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if width <= 0 or height <= 0:
        capture.release()
        raise SpeakerMaskError("Source video has invalid frame dimensions.")
    stride = max(1, round(source_fps / fps))
    saved = 0
    frame_index = 0
    ratios = []
    try:
        with mp.solutions.selfie_segmentation.SelfieSegmentation(
            model_selection=model_selection
        ) as segmenter:
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                if frame_index % stride:
                    frame_index += 1
                    continue
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                result = segmenter.process(rgb)
                if result.segmentation_mask is None:
                    raise SpeakerMaskError(f"Frame {frame_index} returned no segmentation mask.")
                probability = cv2.resize(
                    result.segmentation_mask, (width, height), interpolation=cv2.INTER_LINEAR
                )
                binary = (probability >= threshold).astype(np.uint8) * 255
                binary = cv2.medianBlur(binary, 5)
                ratio = float(np.count_nonzero(binary)) / float(width * height)
                if ratio < 0.005 or ratio > 0.70:
                    raise SpeakerMaskError(
                        f"Frame {frame_index}: implausible foreground coverage {ratio:.1%}; "
                        "refusing unsafe replacement."
                    )
                saved += 1
                ratios.append(ratio)
                cv2.imwrite(str(out / f"frame_{saved:06d}.png"), binary)
                frame_index += 1
    finally:
        capture.release()
    if saved == 0:
        raise SpeakerMaskError("No video frames were segmented.")
    return {
        "mask_dir": str(out),
        "frame_count": saved,
        "fps": fps,
        "source_fps": source_fps,
        "mean_foreground_ratio": sum(ratios) / len(ratios),
        "mode": "mediapipe_single_prominent_person",
        "warning": "Single prominent person only; verify the speaker is the segmented person.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--threshold", type=float, default=0.65)
    args = parser.parse_args()
    print(generate_speaker_masks(args.source, args.output_dir, fps=args.fps,
                                 threshold=args.threshold))


if __name__ == "__main__":
    main()
