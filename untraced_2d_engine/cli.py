import argparse, json
from .engine import render_project

def main() -> None:
    parser = argparse.ArgumentParser(description="Render a UNTRACED 2D scene project")
    parser.add_argument("project"); parser.add_argument("--output", default="rendered_frames")
    parser.add_argument("--aspect", choices=("9:16", "16:9", "4:5"), default="9:16")
    parser.add_argument("--fps", type=int, default=None)
    parser.add_argument("--reference-profile", choices=("cinematic_horror_anime", "romantic_anime_story"), default=None)
    args = parser.parse_args()
    print(json.dumps(render_project(args.project, args.output, args.aspect, args.fps, args.reference_profile), indent=2))

if __name__ == "__main__": main()
