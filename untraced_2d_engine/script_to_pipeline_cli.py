"""Command-line entry point for generic UNTRACED script planning and clip assembly."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from untraced_2d_engine.script_to_pipeline import (
    ScriptPipelineError,
    build_clip_pipeline,
    build_universal_script_plan,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Plan any scene-based story and optionally assemble authored 9:16 clips"
    )
    parser.add_argument("script", help="UTF-8 story script with Scene N headings")
    parser.add_argument("--output-dir", required=True, help="Output directory for the plan and final video")
    parser.add_argument("--clips-dir", help="Optional directory containing scene_N.mp4 clips")
    parser.add_argument("--audio-dir", help="Optional directory containing scene_N.wav narration")
    args = parser.parse_args()

    raw = Path(args.script).read_text(encoding="utf-8")
    result = build_universal_script_plan(raw, args.output_dir)
    if args.clips_dir:
        result["assembly"] = build_clip_pipeline(
            raw, args.output_dir, clips_dir=args.clips_dir, audio_dir=args.audio_dir
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ScriptPipelineError) as exc:
        raise SystemExit(f"UNTRACED: {exc}") from exc
