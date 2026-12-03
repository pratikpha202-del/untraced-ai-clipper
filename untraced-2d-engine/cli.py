"""Command-line entry point for the UNTRACED 2D engine."""
import argparse
import json
from .engine import render_project


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a UNTRACED 2D JSON scene project")
    parser.add_argument("project", help="Path to project.json")
    parser.add_argument("--output", default="rendered_frames")
    parser.add_argument("--aspect", choices=("9:16", "16:9", "4:5"), default="9:16")
    parser.add_argument("--fps", type=int, default=None)
    args = parser.parse_args()
    print(json.dumps(render_project(args.project, args.output, args.aspect, args.fps), indent=2))


if __name__ == "__main__":
    main()
