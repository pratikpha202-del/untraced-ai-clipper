"""CLI for extracting a measurable shot breakdown from a reference video."""
import argparse
import json
from pathlib import Path

from .reference_analyzer import analyze_reference_video


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze a reference video for UNTRACED 2D production")
    parser.add_argument("video", help="Path to the reference MP4/MOV")
    parser.add_argument("--output", default="reference_analysis.json", help="JSON report destination")
    parser.add_argument("--frames-dir", default=None, help="Optional directory for one sample frame per shot")
    parser.add_argument("--threshold", type=float, default=0.30, help="FFmpeg scene-change threshold (0..1)")
    parser.add_argument("--min-shot-duration", type=float, default=0.60)
    args = parser.parse_args()

    report = analyze_reference_video(
        args.video,
        threshold=args.threshold,
        min_shot_duration=args.min_shot_duration,
        sample_frames_dir=args.frames_dir,
    )
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(destination.resolve()), "metadata": report["metadata"],
                      "shot_count": report["analysis"]["shot_count"]}, indent=2))


if __name__ == "__main__":
    main()
