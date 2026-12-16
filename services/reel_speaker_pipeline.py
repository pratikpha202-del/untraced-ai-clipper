"""Fail-closed orchestration for speaker-only source Reel compositing.

This is an integration boundary, not a detector or character animator. It only
runs after upstream components have produced a confident speaker decision,
pose targets explicitly associated with that speaker, per-frame masks, and
transparent animated rig frames. Missing or mismatched evidence is rejected.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping

from services.reel_speaker_replace import compose_speaker_replacement


class ReelPipelineNotReady(RuntimeError):
    """Required speaker/pose/animation artifacts are absent or inconsistent."""


def _numbered_frames(folder: Path) -> list[Path]:
    return sorted(folder.glob("frame_*.png"))


def validate_replacement_bundle(
    *,
    speaker_decision: Mapping,
    pose_targets_json: str,
    speaker_track_id: str,
    speaker_masks_dir: str,
    character_frames_dir: str,
    fps: int,
) -> dict:
    """Validate that all per-frame artifacts belong to one unambiguous speaker."""
    selected = speaker_decision.get("selected_track_id")
    if speaker_decision.get("ambiguous") or not selected:
        raise ReelPipelineNotReady("Main speaker is ambiguous; automatic replacement is blocked.")
    if selected != speaker_track_id:
        raise ReelPipelineNotReady("Pose track does not match the selected speaking face.")
    confidence = float(speaker_decision.get("confidence", 0.0))
    if confidence < 0.58:
        raise ReelPipelineNotReady("Speaker confidence is below the safe replacement threshold.")

    pose_path = Path(pose_targets_json).expanduser().resolve()
    if not pose_path.is_file():
        raise ReelPipelineNotReady("Pose-target JSON is missing.")
    try:
        pose_data = json.loads(pose_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReelPipelineNotReady("Pose-target JSON is unreadable.") from exc
    if int(pose_data.get("fps", 0)) != int(fps):
        raise ReelPipelineNotReady("Pose-target FPS does not match compositor FPS.")
    targets = pose_data.get("targets")
    if not isinstance(targets, list) or not targets:
        raise ReelPipelineNotReady("Pose-target sequence is empty.")
    visible = [item for item in targets if isinstance(item, dict) and item.get("visible")]
    if not visible:
        raise ReelPipelineNotReady("No visible full-body pose targets were detected.")

    masks = _numbered_frames(Path(speaker_masks_dir).expanduser().resolve())
    characters = _numbered_frames(Path(character_frames_dir).expanduser().resolve())
    expected = len(targets)
    if len(masks) != expected or len(characters) != expected:
        raise ReelPipelineNotReady(
            f"Frame-count mismatch: pose={expected}, masks={len(masks)}, character={len(characters)}."
        )
    expected_names = [f"frame_{index:06d}.png" for index in range(1, expected + 1)]
    if [path.name for path in masks] != expected_names or [path.name for path in characters] != expected_names:
        raise ReelPipelineNotReady("Mask/character frame sequence has gaps or non-contiguous numbering.")
    return {
        "speaker_track_id": selected,
        "speaker_confidence": confidence,
        "fps": int(fps),
        "frame_count": expected,
        "visible_pose_frames": len(visible),
    }


def compose_validated_reel(
    source: str,
    output: str,
    *,
    speaker_decision: Mapping,
    pose_targets_json: str,
    speaker_track_id: str,
    speaker_masks_dir: str,
    character_frames_dir: str,
    fps: int = 30,
) -> dict:
    """Compose only a fully validated bundle; source audio is retained by compositor."""
    report = validate_replacement_bundle(
        speaker_decision=speaker_decision,
        pose_targets_json=pose_targets_json,
        speaker_track_id=speaker_track_id,
        speaker_masks_dir=speaker_masks_dir,
        character_frames_dir=character_frames_dir,
        fps=fps,
    )
    result = compose_speaker_replacement(
        source, output, speaker_masks_dir, character_frames_dir, fps=fps
    )
    return {**report, "output": result, "source_audio_policy": "preserve_all_source_audio_streams"}
