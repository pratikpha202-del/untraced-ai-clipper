"""Optional bridge to free/open-source desktop animation tools."""
from __future__ import annotations
import json, os, shutil, subprocess
from pathlib import Path
from typing import Any

class OpenSourceToolError(RuntimeError):
    """An optional open-source renderer could not complete."""

TOOL_PROFILES = {
    "blender": {"role": "3D environment geometry, camera perspective, lighting and render", "website": "https://www.blender.org/"},
    "opentoonz": {"role": "hand-drawn 2D animation, skeleton rigs, IK, Plastic mesh deformation and compositing", "website": "https://opentoonz.github.io/"},
    "krita": {"role": "painted anime character sheets, expressions, props and frame-by-frame animation", "website": "https://krita.org/"},
}

def find_blender(executable: str | None = None) -> str | None:
    candidate = executable or os.environ.get("UNTRACED_BLENDER")
    if candidate:
        resolved = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
        return str(resolved) if resolved else None
    return shutil.which("blender")

def blender_scene_script_path() -> Path:
    return Path(__file__).with_name("blender_scene_builder.py")

def render_blender_environment(kind: str, output_path: str | Path, *, executable: str | None = None, timeout_seconds: int = 240) -> Path:
    """Render a stylized 3D campus/cafe plate using Blender background mode."""
    allowed = {"college_ride", "college_arrival", "walk_to_cafe", "college_end", "cafe_counter", "cafe_talk"}
    if kind not in allowed:
        raise ValueError(f"unsupported environment kind: {kind}")
    binary = find_blender(executable)
    if not binary:
        raise OpenSourceToolError("Blender is not installed. Install the free desktop app or set UNTRACED_BLENDER.")
    script = blender_scene_script_path()
    if not script.is_file():
        raise OpenSourceToolError(f"Blender scene builder is missing: {script}")
    destination = Path(output_path).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = destination.with_suffix(".scene.json")
    payload.write_text(json.dumps({"kind": kind, "output": str(destination)}, indent=2), encoding="utf-8")
    command = [binary, "--background", "--python", str(script), "--", str(payload)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout_seconds, check=False)
    except subprocess.TimeoutExpired as exc:
        raise OpenSourceToolError(f"Blender render timed out after {timeout_seconds}s") from exc
    if result.returncode:
        raise OpenSourceToolError("Blender render failed: " + (result.stderr or result.stdout)[-3000:])
    if not destination.is_file() or destination.stat().st_size == 0:
        raise OpenSourceToolError("Blender exited successfully but did not create the requested image")
    return destination

def toolchain_report() -> dict[str, Any]:
    return {name: {**profile, "available": bool(shutil.which(name))} for name, profile in TOOL_PROFILES.items()}
