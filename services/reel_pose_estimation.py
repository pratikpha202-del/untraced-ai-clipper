"""CPU pose extraction for full-body 2D Reel retargeting.

Uses MediaPipe Pose on an FFmpeg-extracted frame sequence. This estimates one
prominent person's pose; it is not multi-person identity tracking or active
speaker detection. The output is a per-frame motion-target JSON stream for a
separate rig renderer. Missing detections remain explicit gaps.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from services.reel_motion_tracking import pose_to_motion_target, smooth_motion_targets


POSE_LANDMARKS = {
    "left_shoulder": 11, "right_shoulder": 12,
    "left_hip": 23, "right_hip": 24,
    "left_elbow": 13, "right_elbow": 14,
    "left_wrist": 15, "right_wrist": 16,
    "left_knee": 25, "right_knee": 26,
    "left_ankle": 27, "right_ankle": 28,
}


class PoseExtractionError(RuntimeError):
    pass


def pose_landmarks_to_dict(landmarks) -> dict:
    """Convert MediaPipe landmarks; only torso anchors are mandatory."""
    result = {}
    required = {"left_shoulder", "right_shoulder", "left_hip", "right_hip"}
    for name, index in POSE_LANDMARKS.items():
        try:
            point = landmarks[index]
            result[name] = [float(point.x), float(point.y), float(point.visibility)]
        except (IndexError, AttributeError, TypeError, ValueError):
            if name in required:
                return {}
    return result


def _run(command: list[str]) -> None:
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=900)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc))[-2000:]
        raise PoseExtractionError(f"Pose frame extraction failed: {detail}") from exc


def extract_pose_targets(source: str, output_json: str, *, fps: int = 30, smoothing_window: int = 3) -> dict:
    src = Path(source).expanduser().resolve()
    destination = Path(output_json).expanduser().resolve()
    if not src.is_file() or src.stat().st_size <= 0:
        raise FileNotFoundError("Source Reel is missing or empty.")
    if not 1 <= int(fps) <= 60:
        raise ValueError("fps must be between 1 and 60.")
    if smoothing_window < 1 or smoothing_window % 2 == 0:
        raise ValueError("smoothing_window must be a positive odd integer.")
    try:
        import cv2
        import mediapipe as mp
    except ImportError as exc:
        raise PoseExtractionError("Install opencv-python-headless, numpy and mediapipe for CPU pose extraction.") from exc

    targets = []
    pose_landmark_frames = []
    with tempfile.TemporaryDirectory(prefix="untraced-pose-") as temporary:
        frame_dir = Path(temporary)
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
              "-vf", f"fps={int(fps)}", str(frame_dir / "frame_%06d.png")])
        frames = sorted(frame_dir.glob("frame_*.png"))
        if not frames:
            raise PoseExtractionError("No source frames could be decoded for pose extraction.")
        with mp.solutions.pose.Pose(
            static_image_mode=False, model_complexity=1, enable_segmentation=False,
            min_detection_confidence=0.5, min_tracking_confidence=0.5,
        ) as estimator:
            for index, path in enumerate(frames, start=1):
                frame = cv2.imread(str(path), cv2.IMREAD_COLOR)
                if frame is None:
                    raise PoseExtractionError(f"Could not read {path.name}.")
                result = estimator.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                landmarks = getattr(getattr(result, "pose_landmarks", None), "landmark", None)
                landmark_dict = pose_landmarks_to_dict(landmarks) if landmarks else {}
                target = pose_to_motion_target(index, landmark_dict)
                targets.append(target)
                pose_landmark_frames.append(landmark_dict)

    smoothed = smooth_motion_targets(targets, window=smoothing_window)
    payload = {
        "fps": int(fps),
        "frame_count": len(smoothed),
        "detector": "mediapipe_pose_single_person",
        "tracking_scope": "single_person_temporal_pose_not_multi_person_identity",
        "targets": [
            {**target.__dict__, "landmarks": pose_landmark_frames[index]}
            for index, target in enumerate(smoothed)
        ],
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "output_json": str(destination),
        "frame_count": len(smoothed),
        "visible_frames": sum(1 for target in smoothed if target.visible),
        "fps": int(fps),
        "warning": "Single-person pose only; do not use as speaker identity without face-track association.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--smoothing-window", type=int, default=3)
    args = parser.parse_args()
    print(extract_pose_targets(args.source, args.output_json, fps=args.fps,
                               smoothing_window=args.smoothing_window))


if __name__ == "__main__":
    main()
