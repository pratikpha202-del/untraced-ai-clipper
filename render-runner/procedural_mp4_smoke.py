"""End-to-end quota-free 9:16 MP4 smoke test inside the render-runner image."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from untraced_2d_engine.engine import encode_video, render_project
from untraced_2d_engine.procedural_art import build_image_less_project


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="untraced-mp4-smoke-") as directory:
        root = Path(directory)
        project = {
            "title": "UNTRACED procedural MP4 smoke test",
            "aspect_ratio": "9:16",
            "fps": 12,
            "characters": {
                "hero": {
                    "description": (
                        "young adult anime character, short dark hair, expressive eyes, "
                        "navy jacket, consistent proportions"
                    )
                }
            },
            "scenes": [
                {
                    "id": "smoke_scene",
                    "duration_seconds": 1.5,
                    "visual_description": (
                        "A cinematic 2D anime character walks along a deserted railway "
                        "platform at night in light rain and fog."
                    ),
                    "action": "walks slowly forward and looks over one shoulder",
                    "emotion": "alert and cautious",
                    "character_ids": ["hero"],
                }
            ],
        }
        authored = build_image_less_project(project, root)
        project_path = root / "project.json"
        project_path.write_text(json.dumps(authored), encoding="utf-8")

        audio = root / "smoke_voice.wav"
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
                "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(audio),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        frames = root / "frames"
        rendered = render_project(project_path, frames, aspect="9:16", fps=12)
        output = root / "UNTRACED_procedural_smoke.mp4"
        encode_video(frames, output, fps=12, narration=audio)

        if rendered["width"] != 1080 or rendered["height"] != 1920:
            raise SystemExit(f"Unexpected render dimensions: {rendered['width']}x{rendered['height']}")
        if not output.is_file() or output.stat().st_size < 10_000:
            raise SystemExit("FFmpeg did not produce a non-empty MP4.")

        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "stream=codec_type,width,height", "-of", "json", str(output),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        streams = json.loads(probe.stdout).get("streams", [])
        video = next((item for item in streams if item.get("codec_type") == "video"), None)
        audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), None)
        if not video or video.get("width") != 1080 or video.get("height") != 1920:
            raise SystemExit("MP4 is missing the expected 1080x1920 vertical video stream.")
        if not audio_stream:
            raise SystemExit("MP4 is missing its narration/audio stream.")
        print(
            "PROCEDURAL_MP4_SMOKE_OK "
            f"bytes={output.stat().st_size} frames={rendered['frames']} "
            f"resolution={video['width']}x{video['height']} audio=present"
        )


if __name__ == "__main__":
    main()
