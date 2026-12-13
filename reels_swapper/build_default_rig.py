"""Build/validate the adapter manifest from existing 16-part transparent PNG art."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from untraced_2d_engine.rig_assembler import build_character_rig_layout

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets", default="reels_swapper/.work/rig")
    parser.add_argument("--output", default="reels_swapper/.work/rig_layout.json")
    parser.add_argument("--character-id", default="pratik_default")
    args = parser.parse_args()
    root = Path(args.assets)
    layout = build_character_rig_layout(args.character_id, root)
    Path(args.output).write_text(json.dumps(layout, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Validated 16-part rig and wrote", args.output)

if __name__ == "__main__":
    main()
