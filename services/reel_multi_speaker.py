"""Validation and rig assignment for scenes with multiple main speakers.

Each independently tracked speaking person must receive a distinct 2D rig
instance. This module validates upstream speaker tracks and per-person render
artifacts; it does not claim to detect/segment multiple people by itself.
"""
from __future__ import annotations

from pathlib import Path
import math
import json
from typing import Iterable, Mapping


class MultiSpeakerSceneError(ValueError):
    """A multi-speaker scene cannot be safely mapped to distinct 2D characters."""


def _frames(folder: str, label: str) -> list[Path]:
    path = Path(folder).expanduser().resolve()
    if not path.is_dir():
        raise MultiSpeakerSceneError(f"{label} directory is missing: {path}")
    return sorted(path.glob("frame_*.png"))


def validate_multi_speaker_scene(
    assignments: Iterable[Mapping],
    *,
    fps: int,
    frame_count: int,
) -> dict:
    """Validate independent speaker-to-rig assignments for one scene.

    Each assignment contains speaker_track_id, rig_instance_id, mask_dir,
    character_frames_dir, tracking_manifest and speech_intervals (seconds).
    The manifest must attest identity-bound tracking and frame alignment. Simultaneous speech
    is allowed: both rigs remain active and receive their own lip-sync intervals.
    """
    items = list(assignments)
    if not items:
        raise MultiSpeakerSceneError("Scene has no main-speaker assignments.")
    if not 1 <= int(fps) <= 60 or int(frame_count) < 1:
        raise MultiSpeakerSceneError("Invalid scene FPS or frame count.")

    seen_speakers: set[str] = set()
    seen_rigs: set[str] = set()
    normalized = []
    expected_names = [f"frame_{i:06d}.png" for i in range(1, int(frame_count) + 1)]

    for item in items:
        speaker = str(item.get("speaker_track_id", "")).strip()
        rig = str(item.get("rig_instance_id", "")).strip()
        if not speaker or not rig:
            raise MultiSpeakerSceneError("Every speaker needs a track ID and a distinct rig instance ID.")
        if speaker in seen_speakers:
            raise MultiSpeakerSceneError(f"Duplicate speaker track assignment: {speaker}.")
        if rig in seen_rigs:
            raise MultiSpeakerSceneError(
                f"Rig instance {rig} is reused; every main speaker needs a separate 2D character."
            )
        seen_speakers.add(speaker)
        seen_rigs.add(rig)

        intervals = item.get("speech_intervals", [])
        if not isinstance(intervals, (list, tuple)):
            raise MultiSpeakerSceneError(f"Speech intervals for {speaker} must be a list.")
        clean_intervals = []
        for interval in intervals:
            if not isinstance(interval, (list, tuple)) or len(interval) != 2:
                raise MultiSpeakerSceneError(f"Invalid speech interval for {speaker}.")
            start, end = float(interval[0]), float(interval[1])
            duration = int(frame_count) / int(fps)
            if (not math.isfinite(start) or not math.isfinite(end)
                    or start < 0 or end < start
                    or end > duration + 1e-9):
                raise MultiSpeakerSceneError(
                    f"Speech interval for {speaker} falls outside the scene duration ({duration:.3f}s): {interval}."
                )
            clean_intervals.append([start, end])

        manifest_value = item.get("tracking_manifest")
        if not manifest_value:
            raise MultiSpeakerSceneError(
                f"Speaker {speaker} has no identity-tracking manifest; unverified masks are blocked."
            )
        manifest_path = Path(str(manifest_value)).expanduser().resolve()
        if not manifest_path.is_file():
            raise MultiSpeakerSceneError(f"Speaker {speaker} tracking manifest is missing.")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MultiSpeakerSceneError(f"Speaker {speaker} tracking manifest is unreadable.") from exc
        if not isinstance(manifest, dict):
            raise MultiSpeakerSceneError(f"Speaker {speaker} tracking manifest must be an object.")
        if manifest.get("identity_binding_status") != "verified":
            raise MultiSpeakerSceneError(
                f"Speaker {speaker} identity binding is not verified; refusing replacement."
            )
        if str(manifest.get("speaker_track_id", "")) != speaker:
            raise MultiSpeakerSceneError(f"Speaker {speaker} tracking manifest belongs to another track.")
        if int(manifest.get("fps", 0)) != int(fps) or int(manifest.get("frame_count", 0)) != int(frame_count):
            raise MultiSpeakerSceneError(f"Speaker {speaker} tracking manifest FPS/frame count mismatch.")
        tracker = str(manifest.get("tracker", "")).strip()
        if not tracker:
            raise MultiSpeakerSceneError(f"Speaker {speaker} tracking manifest must name its tracker.")

        masks = _frames(str(item.get("mask_dir", "")), f"{speaker} mask")
        chars = _frames(str(item.get("character_frames_dir", "")), f"{speaker} character")
        if [p.name for p in masks] != expected_names:
            raise MultiSpeakerSceneError(f"Speaker {speaker} mask frames are incomplete or misnumbered.")
        if [p.name for p in chars] != expected_names:
            raise MultiSpeakerSceneError(f"Speaker {speaker} character frames are incomplete or misnumbered.")

        normalized.append({
            "speaker_track_id": speaker,
            "rig_instance_id": rig,
            "speech_intervals": clean_intervals,
            "tracking_manifest": str(manifest_path),
            "mask_dir": str(Path(item["mask_dir"]).expanduser().resolve()),
            "character_frames_dir": str(Path(item["character_frames_dir"]).expanduser().resolve()),
            "frame_count": int(frame_count),
            "fps": int(fps),
        })

    # Record overlaps so the renderer can lip-sync both speakers simultaneously.
    overlaps = []
    for index, left in enumerate(normalized):
        for right in normalized[index + 1:]:
            for a0, a1 in left["speech_intervals"]:
                for b0, b1 in right["speech_intervals"]:
                    start, end = max(a0, b0), min(a1, b1)
                    if end > start:
                        overlaps.append({
                            "speaker_track_ids": [left["speaker_track_id"], right["speaker_track_id"]],
                            "start": start,
                            "end": end,
                            "mode": "simultaneous_independent_lipsync",
                        })
    return {
        "speaker_count": len(normalized),
        "fps": int(fps),
        "frame_count": int(frame_count),
        "assignments": normalized,
        "simultaneous_speech": overlaps,
        "policy": "one_distinct_2d_rig_per_main_speaker",
        "non_speaking_people": "preserve_source_video",
    }
