"""Optional OpenBone CLI adapter for zero-cost local rendering.

This adapter is deliberately opt-in. It never invokes npx, downloads packages,
calls hosted APIs, or falls back to a paid provider. Install OpenBone and FFmpeg
locally yourself, then pass the explicit CLI executable path if needed.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class OpenBoneProviderError(RuntimeError):
    """Raised when OpenBone cannot validate or render a local project."""


class OpenBoneVideoProvider:
    """Render an existing .obone/.obonb animation with the local OpenBone CLI."""

    name = "openbone_local"
    cost_class = "local"

    def __init__(self, executable: str = "openbone", timeout_seconds: int = 900) -> None:
        self.executable = str(executable)
        self.timeout_seconds = int(timeout_seconds)
        if self.timeout_seconds < 1:
            raise ValueError("timeout_seconds must be positive")

    def availability(self) -> dict[str, Any]:
        """Report local prerequisites without downloading or installing anything."""
        cli = shutil.which(self.executable)
        ffmpeg = shutil.which("ffmpeg")
        return {
            "available": bool(cli and ffmpeg),
            "provider": self.name,
            "cost_class": self.cost_class,
            "cli_path": cli,
            "ffmpeg_path": ffmpeg,
            "missing": [
                name for name, found in (("openbone CLI", cli), ("FFmpeg", ffmpeg))
                if not found
            ],
            "network_install": False,
            "paid_services": False,
        }

    def validate(self, project_file: str) -> dict[str, Any]:
        source = Path(project_file).expanduser().resolve()
        if source.suffix.lower() not in {".obone", ".obonb"}:
            raise ValueError("OpenBone projects must use .obone or .obonb files")
        if not source.is_file():
            raise FileNotFoundError(f"OpenBone project not found: {source}")
        self._require_tools()
        completed = self._run(["validate", str(source)])
        return {
            "provider": self.name,
            "cost_class": self.cost_class,
            "status": "validated",
            "project_file": str(source),
            "stdout": completed.stdout.strip(),
        }

    def generate(
        self,
        project_file: str,
        output_file: str,
        *,
        animation: str | None = None,
        fps: int | None = None,
        scale: float | None = None,
        duration: float | None = None,
    ) -> dict[str, Any]:
        source = Path(project_file).expanduser().resolve()
        target = Path(output_file).expanduser().resolve()
        if source.suffix.lower() not in {".obone", ".obonb"}:
            raise ValueError("OpenBone projects must use .obone or .obonb files")
        if not source.is_file():
            raise FileNotFoundError(f"OpenBone project not found: {source}")
        if fps is not None and not 1 <= int(fps) <= 60:
            raise ValueError("fps must be between 1 and 60")
        if scale is not None and not 0.05 <= float(scale) <= 4:
            raise ValueError("scale must be between 0.05 and 4")
        if duration is not None and not 0.1 <= float(duration) <= 600:
            raise ValueError("duration must be between 0.1 and 600 seconds")
        self._require_tools()
        validation = self._run(["validate", str(source)])
        target.parent.mkdir(parents=True, exist_ok=True)

        # OpenBone CLI writes <project-basename>.mp4 into --out directory.
        # Stage in a private temp folder so failed renders never overwrite output.
        with tempfile.TemporaryDirectory(prefix=".untraced_openbone_", dir=target.parent) as tmp:
            args = ["export", str(source), "--format", "mp4"]
            if animation:
                args.extend(["--animation", str(animation)])
            if fps is not None:
                args.extend(["--fps", str(int(fps))])
            if scale is not None:
                args.extend(["--scale", str(float(scale))])
            if duration is not None:
                args.extend(["--duration", str(float(duration))])
            args.extend(["--out", tmp])
            rendered = self._run(args)
            candidates = list(Path(tmp).glob("*.mp4"))
            if len(candidates) != 1 or not candidates[0].is_file():
                raise OpenBoneProviderError(
                    "OpenBone completed without producing exactly one MP4 file."
                )
            staged = candidates[0]
            if staged.stat().st_size <= 0:
                raise OpenBoneProviderError("OpenBone produced an empty MP4 file.")
            staged.replace(target)

        return {
            "provider": self.name,
            "cost_class": self.cost_class,
            "status": "completed",
            "video_path": str(target),
            "bytes": target.stat().st_size,
            "project_file": str(source),
            "animation": animation,
            "fps": fps,
            "duration": duration,
            "validation": validation.stdout.strip(),
            "render_log": rendered.stdout.strip(),
            "paid_services": False,
        }

    def _require_tools(self) -> None:
        status = self.availability()
        if not status["available"]:
            missing = ", ".join(status["missing"])
            raise OpenBoneProviderError(
                f"OpenBone local rendering is unavailable; install locally first: {missing}. "
                "No automatic download or paid fallback will be attempted."
            )

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        command = [self.executable, *args]
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise OpenBoneProviderError(
                f"OpenBone command timed out after {self.timeout_seconds} seconds."
            ) from exc
        except OSError as exc:
            raise OpenBoneProviderError(f"Could not start OpenBone CLI: {exc}") from exc
        if result.returncode:
            detail = (result.stderr or result.stdout).strip()
            raise OpenBoneProviderError(
                f"OpenBone command failed ({result.returncode}): {detail[-2000:]}"
            )
        return result
