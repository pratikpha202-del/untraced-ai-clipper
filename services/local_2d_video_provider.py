"""Owned, offline UNTRACED 2D animation provider.

Renders prepared transparent character rigs into MP4 scenes. No hosted
image/video generation API, subscription, credit or paid fallback is used.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from services.procedural_scene_director import compile_owned_scene_project
from untraced_2d_engine.engine import encode_video, render_project


class Local2DVideoProvider:
    """Render authored 2D projects or compile approved script beats locally."""

    name = "untraced_local"
    cost_class = "local"

    def generate(
        self,
        project_file: str,
        output_file: str,
        *,
        aspect: str | None = None,
        fps: int | None = None,
        frame_dir: str | None = None,
    ) -> dict[str, Any]:
        source = Path(project_file).expanduser().resolve()
        target = Path(output_file).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"UNTRACED 2D project not found: {source}")
        rate = int(fps) if fps is not None else None
        if rate is not None and not 1 <= rate <= 60:
            raise ValueError("fps must be between 1 and 60")
        if shutil.which("ffmpeg") is None:
            raise RuntimeError("FFmpeg is required for local MP4 encoding.")
        frames = (
            Path(frame_dir).expanduser().resolve()
            if frame_dir else target.parent / f"{target.stem}_frames"
        )
        result = render_project(source, frames, aspect=aspect, fps=rate)
        video_path = encode_video(frames, target, fps=int(result["fps"]))
        return {
            "provider": self.name,
            "cost_class": self.cost_class,
            "status": "completed",
            "video_path": video_path,
            "frame_dir": str(frames),
            **result,
        }

    def generate_from_scene_plan(
        self,
        animation_plan: dict[str, Any],
        *,
        assets_dir: str,
        scene_backgrounds: dict[str, str],
        character_rigs: dict[str, dict[str, Any]],
        output_file: str,
        fps: int = 24,
        frame_dir: str | None = None,
    ) -> dict[str, Any]:
        """Compile script actions into rig motion and render them with local FFmpeg.

        All background and rig-part asset paths are relative to assets_dir.
        Character art must be supplied as transparent separated parts; this
        method deliberately refuses to fake limb movement from a flattened PNG.
        """
        root = Path(assets_dir).expanduser().resolve()
        if not root.is_dir():
            raise NotADirectoryError(f"UNTRACED assets directory not found: {root}")
        project = compile_owned_scene_project(
            animation_plan,
            scene_backgrounds=scene_backgrounds,
            character_rigs=character_rigs,
            fps=fps,
        )
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", suffix=".json",
            prefix=".untraced_scene_", dir=root, delete=False,
        )
        project_path = Path(handle.name)
        try:
            with handle:
                json.dump(project, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            return self.generate(
                str(project_path), output_file,
                aspect=project["aspect_ratio"], fps=fps, frame_dir=frame_dir,
            )
        finally:
            project_path.unlink(missing_ok=True)
