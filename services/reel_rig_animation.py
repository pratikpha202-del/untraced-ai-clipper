"""Convert tracked full-body pose landmarks into the owned 2D engine's rig keyframes.

This emits a render-spec fragment only. It requires a verified, assembled 16-part
rig and a speaker-associated pose stream; it does not detect people or render video.
"""
from __future__ import annotations

from typing import Any
from copy import deepcopy


CHAIN_LANDMARKS = {
    "left_arm": "left_wrist",
    "right_arm": "right_wrist",
    "left_leg": "left_ankle",
    "right_leg": "right_ankle",
}


class ReelRigAnimationError(ValueError):
    """Pose stream cannot be safely converted into rig animation."""


def _finite(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ReelRigAnimationError(f"{label} must be numeric") from exc
    if not (-1e9 < number < 1e9):
        raise ReelRigAnimationError(f"{label} must be finite")
    return number


def build_rig_animation_spec(
    pose_payload: dict,
    *,
    width: int,
    height: int,
    rig_reference_height: float,
    minimum_visibility: float = 0.45,
) -> dict:
    """Build root keyframes and arm/leg IK target keyframes in engine root-local space.

    Pose payload format: {fps, frame_count, targets:[{frame_index,center_x,
    center_y,scale,rotation_degrees,confidence,visible,landmarks:{name:[x,y,v]}}]}.
    Landmark coordinates are normalized source-frame coordinates. Missing or
    low-visibility joints are omitted so the renderer interpolates only between
    observed samples; callers must reject long gaps before production compositing.
    """
    if not isinstance(pose_payload, dict):
        raise ReelRigAnimationError("pose payload must be an object")
    fps = int(_finite(pose_payload.get("fps"), "fps"))
    frame_count = int(_finite(pose_payload.get("frame_count"), "frame_count"))
    if not 1 <= fps <= 60 or frame_count < 1:
        raise ReelRigAnimationError("fps must be 1..60 and frame_count must be positive")
    if int(width) < 16 or int(height) < 16:
        raise ReelRigAnimationError("source dimensions must be at least 16x16")
    reference_height = _finite(rig_reference_height, "rig_reference_height")
    if reference_height <= 0:
        raise ReelRigAnimationError("rig_reference_height must be positive")
    if not 0.1 <= minimum_visibility <= 1:
        raise ReelRigAnimationError("minimum_visibility must be in 0.1..1")

    targets = pose_payload.get("targets")
    if not isinstance(targets, list) or len(targets) != frame_count:
        raise ReelRigAnimationError("pose target count must match frame_count")
    root_keys = []
    chain_keys = {chain: [] for chain in CHAIN_LANDMARKS}
    seen_frames = set()
    for target in targets:
        if not isinstance(target, dict):
            raise ReelRigAnimationError("each pose target must be an object")
        frame = int(_finite(target.get("frame_index"), "frame_index"))
        if frame in seen_frames or not 1 <= frame <= frame_count:
            raise ReelRigAnimationError("frame indices must be unique and within the sequence")
        seen_frames.add(frame)
        if not target.get("visible"):
            continue
        confidence = _finite(target.get("confidence", 0), "confidence")
        if confidence < minimum_visibility:
            continue
        cx = _finite(target.get("center_x"), "center_x")
        cy = _finite(target.get("center_y"), "center_y")
        relative_scale = _finite(target.get("scale"), "scale")
        rotation = _finite(target.get("rotation_degrees", 0), "rotation_degrees")
        if not 0 <= cx <= 1 or not 0 <= cy <= 1 or not 0.45 <= relative_scale <= 2.5:
            raise ReelRigAnimationError("visible pose anchor or scale is outside safe bounds")
        time = (frame - 1) / fps
        # The tracked shoulder-width scale is relative to a 0.22-frame-width reference.
        # Convert it to a screen-space root scale; rig_reference_height calibrates artwork.
        scale = max(0.15, min(4.0, relative_scale * height / reference_height))
        root_keys.append({
            "time": round(time, 6), "x": round(cx * width, 3),
            "y": round(cy * height, 3), "scale": round(scale, 6),
            "rotation": max(-35.0, min(35.0, rotation)),
        })
        landmarks = target.get("landmarks") or {}
        if not isinstance(landmarks, dict):
            continue
        for chain, landmark_name in CHAIN_LANDMARKS.items():
            point = landmarks.get(landmark_name)
            if not isinstance(point, (list, tuple)) or len(point) < 3:
                continue
            px = _finite(point[0], landmark_name + ".x")
            py = _finite(point[1], landmark_name + ".y")
            visibility = _finite(point[2], landmark_name + ".visibility")
            if visibility < minimum_visibility or not 0 <= px <= 1 or not 0 <= py <= 1:
                continue
            local_x = (px * width - cx * width) / scale
            local_y = (py * height - cy * height) / scale
            chain_keys[chain].append({
                "time": round(time, 6), "x": round(local_x, 3), "y": round(local_y, 3)
            })

    if not root_keys:
        raise ReelRigAnimationError("no confident visible body poses; refusing static-character fallback")
    keyframes = {chain: values for chain, values in chain_keys.items() if values}
    return {
        "fps": fps,
        "frame_count": frame_count,
        "sprite_motion": {"keyframes": root_keys, "easing": "linear"},
        "ik_target_keyframes": keyframes,
        "required_ik_chains": sorted(keyframes),
        "warning": "Requires assembled 16-part rig with matching IK chain IDs and speaker-associated landmarks.",
    }


def apply_rig_animation_spec(
    character_definition: dict,
    sprite: dict,
    animation_spec: dict,
) -> tuple[dict, dict]:
    """Return engine-ready character/sprite dictionaries with pose-driven IK targets."""
    if not isinstance(character_definition, dict) or not isinstance(sprite, dict):
        raise ReelRigAnimationError("character definition and sprite must be objects")
    if not isinstance(animation_spec, dict):
        raise ReelRigAnimationError("animation spec must be an object")
    character = deepcopy(character_definition)
    animated_sprite = deepcopy(sprite)
    chains = character.get("ik_chains")
    if not isinstance(chains, list):
        raise ReelRigAnimationError("character rig must declare IK chains")
    by_id = {str(chain.get("id")): chain for chain in chains if isinstance(chain, dict)}
    if len(by_id) != len(chains):
        raise ReelRigAnimationError("character IK chain IDs must be unique")
    target_frames = animation_spec.get("ik_target_keyframes") or {}
    required = set(animation_spec.get("required_ik_chains") or [])
    missing = required - set(by_id)
    if missing:
        raise ReelRigAnimationError("rig is missing IK chains: " + ", ".join(sorted(missing)))
    rig = character.get("rig")
    if not isinstance(rig, list) or not rig:
        raise ReelRigAnimationError("character definition must include its assembled rig parts")
    # The engine interprets root_local IK targets relative to each chain's
    # shoulder/hip anchor, not relative to the sprite origin. Convert the pose
    # landmarks from sprite-root space into each anchor's local coordinate space.
    try:
        from untraced_2d_engine.engine import _resolve_rig_transforms
        neutral_root = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
        anchor_transforms = _resolve_rig_transforms(rig, {}, 0.0, neutral_root)
    except Exception as exc:
        raise ReelRigAnimationError(f"could not resolve rig anchor transforms: {exc}") from exc
    for chain_id, keyframes in target_frames.items():
        if chain_id not in by_id or not isinstance(keyframes, list) or not keyframes:
            raise ReelRigAnimationError(f"invalid IK target keyframes for {chain_id}")
        chain = by_id[chain_id]
        anchor_id = str(chain.get("root_part", ""))
        if anchor_id not in anchor_transforms:
            raise ReelRigAnimationError(f"IK chain {chain_id} references an unresolved root anchor")
        anchor = anchor_transforms[anchor_id]
        anchor_scale = float(anchor["scale"])
        if not anchor_scale > 0:
            raise ReelRigAnimationError(f"IK chain {chain_id} root anchor has invalid scale")
        angle = __import__("math").radians(float(anchor["rotation"]))
        converted = []
        for frame in keyframes:
            dx = float(frame["x"]) - float(anchor["x"])
            dy = float(frame["y"]) - float(anchor["y"])
            local_x = ( __import__("math").cos(angle) * dx + __import__("math").sin(angle) * dy) / anchor_scale
            local_y = (-__import__("math").sin(angle) * dx + __import__("math").cos(angle) * dy) / anchor_scale
            converted.append({**deepcopy(frame), "x": round(local_x, 3), "y": round(local_y, 3)})
        target = dict(chain.get("target") or {})
        target["space"] = "root_local"
        target["keyframes"] = converted
        chain["target"] = target
    motion = animation_spec.get("sprite_motion") or {}
    keyframes = motion.get("keyframes") if isinstance(motion, dict) else None
    if not isinstance(keyframes, list) or not keyframes:
        raise ReelRigAnimationError("sprite root motion keyframes are missing")
    animated_sprite["keyframes"] = deepcopy(keyframes)
    animated_sprite["easing"] = "linear"
    return character, animated_sprite
