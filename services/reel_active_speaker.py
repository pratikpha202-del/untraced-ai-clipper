"""CPU active-speaker observation extraction for source Reels.

Speech timing comes from faster-whisper and visual mouth motion from MediaPipe
Face Mesh. Face tracks are associated between adjacent sampled frames by
normalized centre distance. This is a conservative lightweight tracker, not a
re-identification model: low-confidence or ambiguous results must be rejected
by select_main_speaker and reviewed rather than guessed.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from services.reel_main_character import SpeakerCandidate, select_main_speaker


class ActiveSpeakerError(RuntimeError):
    pass


# MediaPipe Face Mesh inner-lip landmarks.
_UPPER_LIP = 13
_LOWER_LIP = 14


def speech_intervals_from_transcript(segments: list[Any]) -> list[tuple[float, float]]:
    """Convert Whisper segments/objects into validated speech-active intervals."""
    intervals: list[tuple[float, float]] = []
    for segment in segments:
        start = float(getattr(segment, "start", segment.get("start") if isinstance(segment, dict) else 0))
        end = float(getattr(segment, "end", segment.get("end") if isinstance(segment, dict) else 0))
        text = getattr(segment, "text", segment.get("text", "") if isinstance(segment, dict) else "")
        if text and 0 <= start < end:
            intervals.append((start, end))
    return intervals


def _face_measure(face_landmarks) -> tuple[float, float, float, list[float]]:
    points = face_landmarks.landmark
    xs = [float(p.x) for p in points]
    ys = [float(p.y) for p in points]
    left, right = max(0.0, min(xs)), min(1.0, max(xs))
    top, bottom = max(0.0, min(ys)), min(1.0, max(ys))
    height = max(0.001, bottom - top)
    mouth_open = abs(float(points[_LOWER_LIP].y) - float(points[_UPPER_LIP].y)) / height
    return (left + right) / 2, (top + bottom) / 2, mouth_open, [left, top, right, bottom]


def associate_face_observations(
    detections: list[dict], *, max_center_distance: float = 0.16,
    max_time_gap: float = 0.5,
) -> list[SpeakerCandidate]:
    """Associate nearby faces only across short time gaps; cuts/occlusions start new tracks."""
    if not 0 < max_center_distance <= 1:
        raise ValueError("max_center_distance must be in (0, 1].")
    if not 0 < max_time_gap <= 10:
        raise ValueError("max_time_gap must be in (0, 10].")
    tracks: dict[str, list[dict]] = {}
    previous: dict[str, tuple[float, float, float, str]] = {}
    next_id = 1
    for detection in detections:
        t = float(detection["t"])
        cx, cy = float(detection["cx"]), float(detection["cy"])
        mouth_open = max(0.0, min(1.0, float(detection["mouth_open"])))
        shot_id = str(detection.get("shot_id", "shot-0"))
        choices = []
        for track_id, (px, py, last_time, prior_shot_id) in previous.items():
            # Never carry an identity across a detected cut or a long/invalid gap.
            if shot_id != prior_shot_id or t <= last_time or (t - last_time) > max_time_gap:
                continue
            distance = ((cx - px) ** 2 + (cy - py) ** 2) ** 0.5
            if distance <= max_center_distance:
                choices.append((distance, track_id))
        choices.sort()
        # If two prior tracks are almost equally plausible, do not guess which
        # person this is. Start a fresh track so speaker selection can fail closed.
        if len(choices) > 1 and (choices[1][0] - choices[0][0]) < 0.025:
            choices = []
        if choices:
            _, track_id = choices[0]
        else:
            track_id = f"face-{next_id}"
            next_id += 1
            tracks[track_id] = []
        observations = tracks[track_id]
        prior_open = observations[-1].get("mouth_open", mouth_open) if observations else mouth_open
        motion = min(1.0, abs(mouth_open - prior_open) * 5.0)
        observations.append({
            "t": t,
            "mouth_motion": motion,
            "mouth_open": mouth_open,
            "bbox": detection["bbox"],
        })
        previous[track_id] = (cx, cy, t, shot_id)
    return [
        SpeakerCandidate(track_id, tuple(observations))
        for track_id, observations in tracks.items()
    ]


def detect_active_speaker(
    source: str,
    *,
    language: str = "auto",
    fps: int = 8,
    model_size: str = "tiny",
) -> dict[str, Any]:
    """Transcribe speech, track visible faces and select the speech-synchronous face."""
    src = Path(source).expanduser().resolve()
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError("Source Reel is missing or empty.")
    if not 1 <= int(fps) <= 15:
        raise ValueError("Active-speaker sampling FPS must be between 1 and 15.")
    try:
        import cv2
        import mediapipe as mp
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise ActiveSpeakerError(
            "Install opencv-python-headless, mediapipe and faster-whisper for CPU active-speaker detection."
        ) from exc

    try:
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        segments, _ = model.transcribe(
            str(src), language=None if language == "auto" else language,
            vad_filter=True, word_timestamps=False,
        )
        speech_intervals = speech_intervals_from_transcript(list(segments))
    except Exception as exc:
        raise ActiveSpeakerError(f"Speech timing extraction failed: {exc}") from exc
    if not speech_intervals:
        return {
            "selected_track_id": None, "confidence": 0.0, "ambiguous": True,
            "speech_intervals": [], "candidates": [],
            "reason": "No speech intervals were detected.",
        }

    detections: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="untraced-active-speaker-") as temporary:
        pattern = str(Path(temporary) / "frame_%06d.jpg")
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
            "-vf", f"fps={int(fps)}", "-q:v", "3", pattern,
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=900)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise ActiveSpeakerError(f"Could not sample source frames: {exc}") from exc
        frames = sorted(Path(temporary).glob("frame_*.jpg"))
        if not frames:
            raise ActiveSpeakerError("No frames could be decoded for face tracking.")
        with mp.solutions.face_mesh.FaceMesh(
            static_image_mode=False, max_num_faces=8, refine_landmarks=False,
            min_detection_confidence=0.5, min_tracking_confidence=0.5,
        ) as face_mesh:
            previous_thumbnail = None
            shot_id = 0
            for index, frame_path in enumerate(frames):
                frame = cv2.imread(str(frame_path))
                if frame is None:
                    continue
                # Detect hard cuts from a small grayscale thumbnail. Tracks are
                # deliberately reset at cuts; no face identity is guessed across shots.
                thumbnail = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36))
                if previous_thumbnail is not None:
                    cut_delta = float(cv2.absdiff(thumbnail, previous_thumbnail).mean())
                    if cut_delta >= 42.0:
                        shot_id += 1
                previous_thumbnail = thumbnail
                result = face_mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                timestamp = index / float(fps)
                for face in (getattr(result, "multi_face_landmarks", None) or []):
                    cx, cy, mouth_open, bbox = _face_measure(face)
                    detections.append({
                        "t": timestamp, "cx": cx, "cy": cy,
                        "mouth_open": mouth_open, "bbox": bbox,
                        "shot_id": f"shot-{shot_id}",
                    })

    candidates = associate_face_observations(detections)
    decision = select_main_speaker(candidates, speech_intervals)
    return {
        "selected_track_id": decision.selected_track_id,
        "confidence": decision.confidence,
        "ambiguous": decision.ambiguous,
        "speech_intervals": [[start, end] for start, end in speech_intervals],
        "candidates": list(decision.ranked),
        "reason": None if decision.selected_track_id else "Speaker identity is ambiguous or confidence is too low.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Detect the main speaking face in a source Reel.")
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--language", default="auto")
    parser.add_argument("--fps", type=int, default=8)
    args = parser.parse_args()
    result = detect_active_speaker(args.source, language=args.language, fps=args.fps)
    destination = Path(args.output).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if result["ambiguous"]:
        raise SystemExit("Active speaker could not be selected safely; manual review required.")


if __name__ == "__main__":
    main()
