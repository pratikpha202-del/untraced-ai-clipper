"""Command-line entry point for the UNTRACED script-to-video pipeline."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from untraced_2d_engine.script_to_pipeline import (\n    build_pipeline, build_universal_script_plan, ScriptPipelineError,\n)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Parse a Pratu/Rutuja script and render a native 60 fps 9:16 MP4"
    )
    parser.add_argument("script", help="UTF-8 text file containing Scene N headings and dialogue")
    parser.add_argument("--output-dir", required=True, help="Output directory for project, subtitles and MP4")
    parser.add_argument("--audio-dir", help="Optional directory containing scene_1.wav ... scene_6.wav")
    parser.add_argument("--subtitle-font", help="Optional Devanagari TTF/OTF font for Marathi captions")
    parser.add_argument("--music", help="Optional looping background music file")
    parser.add_argument("--ambience", help="Optional looping ambience/effects bed")
    parser.add_argument(
        "--plan-only", action="store_true",
        help="Accept any scene count and export scene plan, visual prompts and SRT without claiming to render a video",
    )
    parser.add_argument("--style", default=None, help="Optional visual style suffix for universal plan mode")
    args = parser.parse_args()
    try:
        raw_script = Path(args.script).read_text(encoding="utf-8")
        if args.plan_only:
            kwargs = {"style_suffix": args.style} if args.style else {}
            result = build_universal_script_plan(raw_script, args.output_dir, **kwargs)
        else:
            result = build_pipeline(
                raw_script,
                args.output_dir,
                audio_dir=args.audio_dir,
                subtitle_font=args.subtitle_font,
                background_music=args.music,
                ambience=args.ambience,
            )
    except (OSError, ScriptPipelineError) as exc:
        raise SystemExit(f"UNTRACED pipeline failed: {exc}") from exc
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
