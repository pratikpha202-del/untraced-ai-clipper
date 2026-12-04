# Renderer-integrated gait and planted feet

The 2D renderer supports an opt-in `gait` object on a character sprite. It drives
existing authored leg IK chains, applies a small pelvis bob, and adds opposed
arm swing. Existing scenes without `gait` are unchanged.

The character registry must already contain two valid IK chains. The chain IDs
are referenced by the sprite configuration; each chain must have authored
root/upper/lower rig parts and segment lengths. No anatomy is inferred from a
single flattened character image.

Example sprite fragment:

```json
{
  "character_id": "hero",
  "x": 300,
  "y": 800,
  "gait": {
    "speed": 60,
    "ground_y": 1040,
    "period": 1.0,
    "stride_length": 60,
    "foot_lift": 20,
    "stance_fraction": 0.6,
    "pelvis_bob": 4,
    "arm_swing": 18,
    "left_foot_chain": "left_leg_ik",
    "right_foot_chain": "right_leg_ik",
    "left_arm_part": "upper_arm_l",
    "right_arm_part": "upper_arm_r"
  }
}
```

- `speed` is the character root's horizontal world speed in pixels/second.
- `ground_y` is the world-space floor line.
- `left_foot_chain` and `right_foot_chain` must match two distinct IDs in the
  character's `ik_chains` array.
- Optional arm part IDs receive opposed rotations. Do not also animate their
  rotation with rotation keyframes.
- Gait is deterministic and sampled from scene-local time; no paid API or
  generated asset service is used.

The current solver assumes constant horizontal root speed during the gait
cycle. For curved paths, acceleration, stairs, slopes, and uneven terrain,
the motion planner must supply trajectory-aware foot contacts in a later step.
