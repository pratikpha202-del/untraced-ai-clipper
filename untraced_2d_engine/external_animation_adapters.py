"""Safe command-line adapters for free, locally installed 2D animation tools.

Adapters export PNG frame sequences only. They never invoke hosted inference,
paid services, video generation APIs, shell=True, or arbitrary command strings.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path


class AnimationAdapterError(RuntimeError):
    """An external animation tool could not render a valid frame sequence."""


@dataclass(frozen=True)
class AdapterResult:
    status: str
    adapter: str
    frames: tuple[str, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class AdapterSpec:
    id: str
    executable: str
    extensions: tuple[str, ...]
    project_format: str


ADAPTERS = {
    "blender-grease-pencil": AdapterSpec(
        "blender-grease-pencil", "blender", (".blend",), "Blender project"
    ),
    "synfig": AdapterSpec("synfig", "synfig", (".sif", ".sifz"), "Synfig project"),
    "rigby2d": AdapterSpec("rigby2d", "rigby", (".rigby",), "Rigby2D film project"),
}


def available_adapters(which=shutil.which) -> dict[str, bool]:
    """Return executable availability without attempting to install software."""
    return {key: bool(which(spec.executable)) for key, spec in ADAPTERS.items()}


def _validate(project_file: str | Path, output_dir: str | Path, fps: int,
              start_frame: int, end_frame: int, timeout_seconds: int) -> tuple[Path, Path]:
    project = Path(project_file).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    if not project.is_file():
        raise AnimationAdapterError(f"Animation project does not exist: {project}")
    if fps < 1 or fps > 60:
        raise AnimationAdapterError("fps must be between 1 and 60")
    if start_frame < 1 or end_frame < start_frame or end_frame - start_frame > 3600:
        raise AnimationAdapterError("Invalid or excessive animation frame range")
    if timeout_seconds < 1 or timeout_seconds > 7200:
        raise AnimationAdapterError("timeout_seconds must be between 1 and 7200")
    output.mkdir(parents=True, exist_ok=True)
    return project, output


def build_command(adapter_id: str, executable: str, project: Path, output: Path,
                  fps: int, start_frame: int, end_frame: int) -> list[str]:
    """Build a deterministic CLI command from a fixed allow-listed adapter."""
    if adapter_id == "blender-grease-pencil":
        return [
            executable, "--background", str(project),
            "--frame-start", str(start_frame), "--frame-end", str(end_frame),
            "--render-output", str(output / "frame_"),
            "--render-format", "PNG", "--render-anim",
        ]
    if adapter_id == "synfig":
        begin_time = (start_frame - 1) / fps
        end_time = (end_frame - 1) / fps
        return [
            executable, "-t", "png", str(project),
            "-o", str(output / "frame.png"),
            "--fps", str(fps),
            "--begin-time", f"{begin_time:.6f}",
            "--end-time", f"{end_time:.6f}",
        ]
    if adapter_id == "rigby2d":
        # Rigby2D's documented CLI renders every authored animation to a PNG
        # sequence. The project's own film settings remain authoritative.
        return [
            executable, "render", str(project), "--all",
            "--out", str(output), "--format", "png",
            "--engine", "chromium", "--json",
        ]
    raise AnimationAdapterError(f"Adapter is not allow-listed: {adapter_id}")


def render_external_animation(
    project_file: str | Path,
    output_dir: str | Path,
    *,
    adapter_id: str | None = None,
    fps: int = 24,
    start_frame: int = 1,
    end_frame: int = 24,
    timeout_seconds: int = 900,
    which=shutil.which,
    runner=subprocess.run,
) -> dict:
    """Render an existing .blend, .sif/.sifz or .rigby project to PNG frames."""
    project, output = _validate(
        project_file, output_dir, fps, start_frame, end_frame, timeout_seconds
    )
    selected = adapter_id
    if selected is None:
        selected = next(
            (key for key, spec in ADAPTERS.items() if project.suffix.lower() in spec.extensions),
            None,
        )
    if selected not in ADAPTERS:
        return asdict(AdapterResult(
            "unsupported_project", selected or "none",
            reason=f"No automated CLI adapter supports {project.suffix or 'this file type'}.",
        ))
    spec = ADAPTERS[selected]
    if project.suffix.lower() not in spec.extensions:
        raise AnimationAdapterError(
            f"{selected} requires one of: {', '.join(spec.extensions)}"
        )
    executable = which(spec.executable)
    if not executable:
        return asdict(AdapterResult(
            "adapter_unavailable", selected,
            reason=f"{spec.executable} is not installed; use the UNTRACED native engine or install the free tool.",
        ))
    if list(output.glob("*.png")):
        return asdict(AdapterResult(
            "adapter_failed", selected,
            reason="Output folder already contains PNG files; use a clean output folder.",
        ))
    with tempfile.TemporaryDirectory(prefix=".untraced-adapter-", dir=output) as raw_dir:
        raw_output = Path(raw_dir)
        command = build_command(selected, executable, project, raw_output, fps, start_frame, end_frame)
        if selected == "rigby2d":
            command = build_command(selected, executable, project, output, fps, start_frame, end_frame)
        try:
            completed = runner(
                command, check=False, capture_output=True, text=True,
                timeout=timeout_seconds, shell=False,
            )
        except subprocess.TimeoutExpired:
            return asdict(AdapterResult(
                "timeout", selected, reason=f"External render exceeded {timeout_seconds} seconds."
            ))
        except OSError as exc:
            return asdict(AdapterResult("adapter_failed", selected, reason=str(exc)))
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "External renderer failed").strip()
            return asdict(AdapterResult("adapter_failed", selected, reason=detail[-2000:]))
        frame_root = output if selected == "rigby2d" else raw_output
        raw_frames = sorted(
            path for path in frame_root.glob("*.png")
            if path.is_file() and path.stat().st_size > 0
        )
        if not raw_frames:
            return asdict(AdapterResult(
                "adapter_failed", selected,
                reason="Renderer exited successfully but produced no PNG frame sequence.",
            ))
        normalized = []
        for index, frame in enumerate(raw_frames):
            target = output / f"frame_{index:06d}.png"
            if frame.resolve() != target.resolve():
                shutil.copyfile(frame, target)
            normalized.append(str(target))
    return asdict(AdapterResult("rendered", selected, frames=tuple(normalized)))


def adapter_manifest(result: dict, *, fps: int) -> dict:
    """Convert an adapter result into the native engine's explicit frame-sequence contract."""
    if result.get("status") != "rendered" or not result.get("frames"):
        raise AnimationAdapterError("Only a validated rendered frame sequence can be manifested.")
    return {
        "schema_version": 1,
        "source_adapter": result["adapter"],
        "fps": int(fps),
        "frame_count": len(result["frames"]),
        "frames": [Path(item).name for item in result["frames"]],
        "format": "png_sequence",
        "license_note": "The project author remains responsible for rights to source artwork.",
    }
