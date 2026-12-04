"""Gemini visual quality reviewer for UNTRACED rendered MP4s.

Reviews sampled frames only. It does not claim to measure motion smoothness or
lip-sync from a silent/image-only contact sheet.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

# GitHub Actions may define the variable but leave it empty. Treat that the
# same as an unset variable so generate_content never receives model="".
DEFAULT_MODEL = os.getenv("GEMINI_REVIEW_MODEL", "").strip() or "gemini-3.5-flash-lite"


def build_review_prompt(frame_count: int) -> str:
    return f"""
You are the independent visual-quality reviewer for UNTRACED, a premium 2D
animation pipeline. Review this ordered contact sheet of {frame_count} frames
sampled from one rendered video (read left-to-right, top-to-bottom).

Assess only what is visible. Do not invent motion between samples and do not
claim lip-sync/audio quality can be assessed from silent frames. Be strict:
this is intended to look like polished, cinematic 2D animation, not a slideshow
or a still image with crude cutout movement.

Return a concise Markdown report with:
1. Overall visual quality score /10 and verdict: PASS or NEEDS WORK.
2. Character consistency: face, hair, proportions, clothing, line art and colors.
3. Animation evidence: pose/expression variation visible across frames; flag
   static/repeated poses, detached-looking parts, awkward deformation or jitter
   only when supported by the samples.
4. Scene/background depth, parallax evidence, lighting and composition.
5. Top five concrete defects, ranked by severity, citing frame positions.
6. Specific actionable engineering changes for the renderer (not generic advice).
7. What cannot be judged from these frames (especially audio/lip-sync and true FPS).

Never give a PASS if major character/visual defects are evident. Do not praise
weak output to be encouraging. Separate observed defects from uncertain guesses.
"""


def review_frames(frame_paths: list[Path], output_path: Path) -> str:
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Gemini review skipped: GOOGLE_API_KEY/GEMINI_API_KEY is not configured.")
    if not frame_paths:
        raise ValueError("No sampled frames were supplied.")
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError("Install google-genai to run Gemini visual review.") from exc

    contents: list[object] = [build_review_prompt(len(frame_paths))]
    for path in frame_paths:
        if not path.is_file():
            raise FileNotFoundError(path)
        contents.append(types.Part.from_bytes(data=path.read_bytes(), mime_type="image/jpeg"))
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=DEFAULT_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(temperature=0.2, max_output_tokens=3000),
    )
    report = (response.text or "").strip()
    if len(report) < 100:
        raise RuntimeError("Gemini returned an empty or incomplete visual review.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("# UNTRACED Gemini Visual Quality Review\n\n" + report + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames-dir", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    frames = sorted(Path(args.frames_dir).glob("frame_*.jpg"))
    report = review_frames(frames, Path(args.output))
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
