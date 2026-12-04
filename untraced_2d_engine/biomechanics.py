"""Deterministic 2D biomechanics helpers for procedural character motion."""
from __future__ import annotations
import math


def solve_two_bone_ik(hip, target, upper_length, lower_length, bend=1):
    """Return knee point and segment angles; clamp target to the reachable annulus."""
    if upper_length <= 0 or lower_length <= 0 or bend not in (-1, 1):
        raise ValueError("limb lengths must be positive and bend must be -1 or 1")
    dx, dy = target[0] - hip[0], target[1] - hip[1]
    distance = math.hypot(dx, dy)
    if distance < 1e-9:
        dx, dy, distance = 1e-9, 0.0, 1e-9
    reach = min(upper_length + lower_length - 1e-6,
                max(abs(upper_length - lower_length) + 1e-6, distance))
    ux, uy = dx / distance, dy / distance
    along = (upper_length**2 - lower_length**2 + reach**2) / (2 * reach)
    height = math.sqrt(max(0.0, upper_length**2 - along**2))
    reachable_target = (hip[0] + ux * reach, hip[1] + uy * reach)
    knee = (hip[0] + ux * along - bend * uy * height,
            hip[1] + uy * along + bend * ux * height)
    return (knee, reachable_target,
            math.atan2(knee[1]-hip[1], knee[0]-hip[0]),
            math.atan2(reachable_target[1]-knee[1], reachable_target[0]-knee[0]))


def support_margin(center_of_mass, support_min_x, support_max_x):
    """Signed horizontal balance margin; positive means COM is over support."""
    if support_min_x > support_max_x:
        raise ValueError("support interval is inverted")
    return min(center_of_mass[0] - support_min_x, support_max_x - center_of_mass[0])


def damped_spring_step(position, velocity, target, dt, stiffness=42.0, damping=12.0):
    """Stable semi-implicit spring-damper integration for one bounded timestep."""
    if dt <= 0 or dt > 0.1 or stiffness <= 0 or damping < 0:
        raise ValueError("invalid spring timestep or coefficients")
    acceleration = stiffness * (target - position) - damping * velocity
    next_velocity = velocity + acceleration * dt
    return position + next_velocity * dt, next_velocity


def biomechanical_walk_keyframes(x, y, duration, action, samples_per_second=12):
    """Create repeatable gait keyframes with stride, bounce and torso counter-rotation.

    The renderer currently applies these transforms to the complete sprite.
    The IK solver above is ready for the next articulated layered-rig stage.
    """
    if duration <= 0 or duration > 120 or not 2 <= samples_per_second <= 30:
        raise ValueError("invalid gait duration or sampling rate")
    mode = action.lower()
    running = any(word in mode for word in ("run", "sprint", "धाव"))
    frequency = 2.45 if running else 1.65
    stride = 82.0 if running else 48.0
    lift = 13.0 if running else 7.0
    lean = 7.0 if running else 3.0
    count = max(2, math.ceil(duration * samples_per_second))
    body_y = body_v = 0.0
    frames = []
    for index in range(count + 1):
        t = duration * index / count
        phase = 2.0 * math.pi * frequency * t
        target_bob = -lift * (0.5 - 0.5 * math.cos(2.0 * phase))
        dt = duration / count if index else 1.0 / samples_per_second
        body_y, body_v = damped_spring_step(body_y, body_v, target_bob, min(dt, 0.1))
        progress = stride * frequency * t * 0.5
        frames.append({"time": round(t, 5), "x": round(x + progress, 4),
                       "y": round(y + body_y, 4),
                       "rotation": round(lean + math.sin(phase) * (2.8 if running else 1.4), 4),
                       "scale": 1.0})
    return frames
