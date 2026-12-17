"""CPU full-body landmark extraction using optional local MediaPipe Pose.

No model weights or network calls are downloaded here. Install MediaPipe in the
runner; frames without a confident person pose fail closed rather than
producing fabricated keyframes.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable

from PIL import Image


class PoseExtractionError(ValueError):
    """A source frame cannot produce a trustworthy full-body pose."""


# MediaPipe Pose landmark indices (33-point pose schema).
_LANDMARK_INDEX = {
    "left_shoulder": 11, "right_shoulder": 12,
    "left_elbow": 13, "right_elbow": 14,
    "left_wrist": 15, "right_wrist": 16,
    "left_hip": 23, "right_hip": 24,
    "left_knee": 25, "right_knee": 26,
    "left_ankle": 27, "right_ankle": 28,
}


def extract_pose_sequence(
    frame_paths: Iterable[str | Path],
    timestamps: Iterable[float],
    *,
    pose_detector: Any | None = None,
    min_visibility: float = 0.55,
) -> list[dict[str, Any]]:
    """Measure normalized full-body landmarks for timestamped RGB image frames.

    If pose_detector is omitted, uses an installed local
    mediapipe.solutions.pose.Pose runtime (CPU by default). A detector may be
    injected for tests; it must expose process(rgb_array) and optionally
    close(). The function never fetches model assets from the network.
    """
    paths = list(frame_paths)
    try:
        times = [float(value) for value in timestamps]
    except (TypeError, ValueError) as exc:
        raise PoseExtractionError("timestamps must be numeric") from exc
    if len(paths) < 2 or len(paths) != len(times):
        raise PoseExtractionError("at least two frame paths and matching timestamps are required")
    if any(not math.isfinite(t) or t < 0 for t in times) or any(
        b <= a for a, b in zip(times, times[1:])
    ):
        raise PoseExtractionError("timestamps must be non-negative and strictly increasing")
    if not math.isfinite(min_visibility) or not 0.0 <= min_visibility <= 1.0:
        raise PoseExtractionError("min_visibility must be between 0 and 1")

    owns_detector = pose_detector is None
    if owns_detector:
        try:
            import mediapipe as mp
            pose_detector = mp.solutions.pose.Pose(
                static_image_mode=True, model_complexity=1,
                enable_segmentation=False,
                min_detection_confidence=min_visibility,
            )
        except (ImportError, AttributeError) as exc:
            raise PoseExtractionError(
                "local MediaPipe Pose is unavailable; install mediapipe in the render runner"
            ) from exc

    output: list[dict[str, Any]] = []
    try:
        for index, (path, timestamp) in enumerate(zip(paths, times)):
            source_path = Path(path)
            if not source_path.is_file():
                raise PoseExtractionError(f"frame {index} is missing: {source_path}")
            try:
                import numpy as np
                with Image.open(source_path) as opened:
                    opened.load()
                    rgb = np.asarray(opened.convert("RGB"))
            except Exception as exc:
                raise PoseExtractionError(f"frame {index} cannot be decoded as RGB") from exc

            result = pose_detector.process(rgb)
            pose = getattr(result, "pose_landmarks", None)
            points = getattr(pose, "landmark", None) if pose is not None else None
            if points is None or len(points) <= max(_LANDMARK_INDEX.values()):
                raise PoseExtractionError(f"frame {index} has no detected full-body pose")
            landmarks: dict[str, dict[str, float]] = {}
            for name, landmark_index in _LANDMARK_INDEX.items():
                point = points[landmark_index]
                x, y = float(point.x), float(point.y)
                visibility = float(getattr(point, "visibility", 1.0))
                if not all(math.isfinite(value) for value in (x, y, visibility)):
                    raise PoseExtractionError(f"frame {index} has non-finite {name} landmark")
                if (not 0.0 <= x <= 1.0 or not 0.0 <= y <= 1.0
                        or not 0.0 <= visibility <= 1.0 or visibility < min_visibility):
                    raise PoseExtractionError(
                        f"frame {index} has low-confidence/out-of-frame {name} landmark"
                    )
                landmarks[name] = {"x": x, "y": y, "visibility": visibility}
            output.append({"time": round(timestamp, 6), "landmarks": landmarks})
    finally:
        if owns_detector and hasattr(pose_detector, "close"):
            pose_detector.close()
    return output
