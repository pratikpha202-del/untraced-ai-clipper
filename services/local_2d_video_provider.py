"""Owned, offline UNTRACED 2D animation provider.

Renders project-authored scenes into PNG frames and encodes them as MP4.
This path does not call hosted generation APIs or consume generation credits.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from untraced_2d_engine.engine import encode_video, render_project


class Local2DVideoProvider:
    """Render an existing UNTRACED 2D project entirely from local assets."""

    name = "untraced_local"
    cost_class = "local"

    def generate(
        self,
        project_file: str,
        output_file: str,
        *,
        aspect: str = "9:16",
        fps: int | None = None,
        frame_dir: str | None = None,
    ) -> dict[str, Any]:
        source = Path(project_file).expanduser().resolve()
        target = Path(output_file).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"UNTRACED 2D project not found: {source}")
        rate = int(fps or 24)
        if not 1 <= rate <= 60:
            raise ValueError("fps must be between 1 and 60")
        if shutil.which("ffmpeg") is None:
            raise RuntimeError("FFmpeg is required for local MP4 encoding.")
        frames = (
            Path(frame_dir).expanduser().resolve()
            if frame_dir else target.parent / f"{target.stem}_frames"
        )
        result = render_project(source, frames, aspect=aspect, fps=rate)
        video_path = encode_video(frames, target, fps=rate)
        return {
            "provider": self.name,
            "cost_class": self.cost_class,
            "status": "completed",
            "video_path": video_path,
            "frame_dir": str(frames),
            **result,
        }
