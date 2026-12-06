"""End-to-end script parser and local 60 fps video pipeline for UNTRACED.

This module reuses the owned Pratu/Rutuja scene builder and renderer. It does
not call hosted image, video, speech or subtitle-generation APIs.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from untraced_2d_engine.engine import encode_video, render_project
from untraced_2d_engine.story_character_bible import derive_story_character_bible
from untraced_2d_engine.examples.build_pratu_rutuja_college_scene import (
    DURATIONS,
    FPS,
    build_project,
)

WIDTH, HEIGHT = 1080, 1920
STYLE_SUFFIX = (
    "original 2D anime cinematic artwork, vertical 9:16 composition, "
    "consistent Pratu and Rutuja identity, layered campus environment, "
    "expressive acting, natural body mechanics, soft cinematic lighting"
)
SCENE_HINTS = {
    1: "morning motorcycle ride toward college, roadside trees and golden sunlight",
    2: "college entrance, motorcycle slows and parks safely near the gate",
    3: "both characters dismount and smile, then begin walking side by side",
    4: "college corridor and campus walkway leading toward the cafeteria",
    5: "warm cafeteria, ordering coffee and sitting together at a table",
    6: "coffee cups by the window, warm sunlight and a gentle camera pullback",
}
HEADING = re.compile(
    r"^Scene\s+(\d+)(?:\s*[–:-]\s*([^(]+?))?"
    r"(?:\s*(?:\(\s*|/\s*)(\d+(?:\.\d+)?)\s*(?:–|-|to)\s*"
    r"(\d+(?:\.\d+)?)\s*s(?:ec)?\s*\)?)?$",
    re.IGNORECASE,
)
DEFAULT_SCENE_DURATION = 8.0
NON_DIALOGUE_LABELS = {"duration", "format", "visual", "scene", "action", "bg", "ending text"}


class ScriptPipelineError(ValueError):
    """Invalid script, media, subtitle font or render configuration."""


def build_visual_prompt(scene_number: int, visual_text: str) -> str:
    hint = SCENE_HINTS.get(scene_number, visual_text.strip())
    detail = visual_text.strip()
    return f"{hint}. {detail}. {STYLE_SUFFIX}" if detail else f"{hint}. {STYLE_SUFFIX}"


def parse_script(raw_script: str) -> list[dict[str, Any]]:
    """Parse numbered scene headings, visual descriptions and speaker dialogue."""
    if not isinstance(raw_script, str) or not raw_script.strip():
        raise ScriptPipelineError("script must be non-empty text")
    lines = raw_script.splitlines()
    scenes: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    ending_started = False
    ending_lines: list[str] = []
    next_start = 0.0

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"Ending Text\s*:", line, re.IGNORECASE):
            ending_started = True
            value = re.sub(r"^Ending Text\s*:\s*", "", line, flags=re.IGNORECASE)
            if value:
                ending_lines.append(value)
            continue
        if ending_started:
            ending_lines.append(line)
            continue
        match = HEADING.match(line)
        if match:
            number = int(match.group(1))
            start = float(match.group(3)) if match.group(3) is not None else next_start
            if current is not None:
                # A later explicit start closes an untimed preceding scene.
                # Explicitly timed scenes still undergo strict overlap checks.
                if not current.get("has_explicit_timing") and match.group(3) is not None:
                    if start <= float(current["start_sec"]):
                        raise ScriptPipelineError("scene time ranges must not overlap")
                    current["end_sec"] = start
                    current["duration_sec"] = start - float(current["start_sec"])
                scenes.append(current)
            end = float(match.group(4)) if match.group(4) is not None else start + DEFAULT_SCENE_DURATION
            if end <= start:
                raise ScriptPipelineError(f"scene {number} end time must be after start time")
            next_start = end
            current = {
                "scene_number": number,
                "title": (match.group(2) or f"Scene {number}").strip(),
                "start_sec": start,
                "end_sec": end,
                "duration_sec": end - start,
                "has_explicit_timing": match.group(3) is not None,
                "visual": "",
                "dialogues": [],
            }
            continue
        if current is None:
            continue
        visual_match = re.match(r"(?:Visual|Scene|Action|BG)\s*:\s*(.*)", line, re.IGNORECASE)
        if visual_match:
            current["visual"] = " ".join(filter(None, [current["visual"], visual_match.group(1).strip()]))
            continue
        dialogue_match = re.match(
            r"([A-Za-z\u0900-\u097F_][A-Za-z\u0900-\u097F0-9_ \-]{0,38})"
            r"\s*:\s*[“\"']?(.*?)[”\"']?$", line
        )
        if not dialogue_match:
            dialogue_match = re.match(
                r"([A-Za-z\u0900-\u097F_][A-Za-z\u0900-\u097F0-9_ \-]{0,38})"
                r"\s+[–-]\s+(.+)$", line
            )
        if dialogue_match and dialogue_match.group(1).strip().lower() not in NON_DIALOGUE_LABELS:
            speaker = dialogue_match.group(1).strip()
            text = dialogue_match.group(2).strip()
            if text:
                current["dialogues"].append({"speaker": speaker, "text": text})
        elif not dialogue_match:
            current["visual"] = " ".join(filter(None, [current["visual"], line]))

    if current is not None:
        scenes.append(current)
    if not scenes:
        raise ScriptPipelineError("no Scene N – Title (start–end sec) blocks found")
    numbers = [scene["scene_number"] for scene in scenes]
    if len(numbers) != len(set(numbers)):
        raise ScriptPipelineError("scene numbers must be unique")
    scenes.sort(key=lambda item: item["start_sec"])
    for previous, following in zip(scenes, scenes[1:]):
        if following["start_sec"] < previous["end_sec"] - 1e-6:
            raise ScriptPipelineError("scene time ranges must not overlap")
    for scene in scenes:
        scene["visual_prompt"] = build_visual_prompt(scene["scene_number"], scene["visual"])
    ending = extract_ending_text("\n".join(ending_lines)) if ending_lines else None
    for scene in scenes:
        scene["ending"] = ending if ending_lines and scene is scenes[-1] else None
    return scenes


def extract_ending_text(text: str) -> dict[str, str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return {
        "quote": lines[0] if lines else "Some college days become beautiful memories.",
        "brand": lines[1] if len(lines) > 1 else "UNTRACED",
    }



def build_universal_script_plan(
    raw_script: str,
    output_dir: str | Path,
    *,
    style_suffix: str = (
        "original 2D anime cinematic illustration, vertical 9:16 composition, "
        "expressive acting, coherent character design, layered environment, "
        "natural body mechanics and cinematic lighting"
    ),
) -> dict[str, str]:
    """Create a script-agnostic scene plan, prompt list and Marathi-capable SRT.

    This plan stage accepts any scene count. Rendering still requires a matching
    authored character/scene project; prompts alone are never treated as video.
    """
    scenes = parse_script(raw_script)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    bible = derive_story_character_bible(raw_script, scenes)
    character_profiles = bible["characters"]
    speakers = [item["display_name"] for item in character_profiles]
    character_by_name = {item["display_name"].casefold(): item for item in character_profiles}
    character_bible_line = (
        "LOCKED CANONICAL CAST: " + "; ".join(
            f"{item['display_name']} (ID: {item['character_id']})" for item in character_profiles
        ) if character_profiles else "No named on-screen cast detected; use only script-defined subjects."
    )
    for scene in scenes:
        visual = scene["visual"] or scene["title"]
        scene_names = set()
        for dialogue in scene["dialogues"]:
            name = dialogue["speaker"].casefold()
            if name in character_by_name:
                scene_names.add(name)
        scene_text = " ".join([scene["visual"], *(str(item.get("text", "")) for item in scene["dialogues"])]).casefold()
        for name in character_by_name:
            if name in scene_text:
                scene_names.add(name)
        scene_character_ids = [
            character_by_name[name]["character_id"] for name in character_by_name if name in scene_names
        ]
        scene["character_ids"] = scene_character_ids
        scene["visual_prompt"] = (
            f"{visual}. {scene['title']}. {character_bible_line}. "
            f"Use only these story characters in this scene: {', '.join(scene_character_ids) or 'as explicitly described in the scene'}. "
            "Match each character's canonical generated reference exactly; do not redesign faces, hair, body proportions or base costume. "
            f"{style_suffix}"
        )
        scene["clip_path"] = f"clips/scene_{scene['scene_number']}.mp4"
        scene["audio_path"] = f"audio/scene_{scene['scene_number']}.wav"
        scene["srt_path"] = "subtitles.srt"
    bible_path = out / "character_bible.json"
    bible_path.write_text(json.dumps(bible, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    plan = {
        "resolution": f"{WIDTH}x{HEIGHT}",
        "fps": FPS,
        "scene_count": len(scenes),
        "character_count": bible["character_count"],
        "duration_seconds": round(sum(scene["duration_sec"] for scene in scenes), 3),
        "characters": speakers,
        "character_bible": str(bible_path),
        "character_profiles": character_profiles,
        "scenes": scenes,
    }
    plan_path = out / "scenes_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    prompts_path = out / "ready_prompts.txt"
    prompts_path.write_text(
        "\n\n".join(
            f"=== Scene {scene['scene_number']}: {scene['title']} ({scene['duration_sec']:.2f}s) ===\n"
            f"Prompt: {scene['visual_prompt']}\n"
            f"Save clip as: {scene['clip_path']}"
            for scene in scenes
        ) + "\n",
        encoding="utf-8",
    )
    subtitles_path = out / "subtitles.srt"
    _write_srt(scenes, [scene["duration_sec"] for scene in scenes], subtitles_path)
    return {
        "scene_plan": str(plan_path),
        "prompts": str(prompts_path),
        "subtitles": str(subtitles_path),
        "scene_count": str(len(scenes)),
        "character_count": str(bible["character_count"]),
        "character_bible": str(bible_path),
    }


def _run(command: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise ScriptPipelineError(f"required executable not found: {command[0]}") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc))[-3000:]
        raise ScriptPipelineError(f"command failed ({command[0]}): {detail}") from exc


def probe_duration(path: Path) -> float:
    if not path.is_file():
        raise ScriptPipelineError(f"audio file not found: {path}")
    result = _run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ])
    try:
        duration = float(result.stdout.strip())
    except ValueError as exc:
        raise ScriptPipelineError(f"could not read media duration: {path.name}") from exc
    if duration <= 0:
        raise ScriptPipelineError(f"audio duration must be positive: {path.name}")
    return duration


def _scale_keyframe_times(value: Any, factor: float) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if keyframes := (isinstance(child, list) and child and
                             all(isinstance(item, dict) and "time" in item for item in child)):
                for item in child:
                    item["time"] = round(float(item["time"]) * factor, 6)
            else:
                _scale_keyframe_times(child, factor)
    elif isinstance(value, list):
        for child in value:
            _scale_keyframe_times(child, factor)


def _subtitle_font(script: str, supplied: str | Path | None) -> tuple[Path | None, str]:
    has_devanagari = bool(re.search(r"[\u0900-\u097f]", script))
    if supplied is not None:
        font = Path(supplied).expanduser().resolve()
        if not font.is_file():
            raise ScriptPipelineError(f"subtitle font not found: {font}")
        return font, "Noto Sans Devanagari"
    if has_devanagari:
        candidates = [
            Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansDevanagariUI-Regular.ttf"),
            Path("/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.ttf"),
        ]
        for candidate in candidates:
            if candidate.is_file():
                return candidate, "Noto Sans Devanagari"
        raise ScriptPipelineError(
            "Marathi subtitles need a Devanagari font. Supply subtitle_font "
            "(for example NotoSansDevanagari-Regular.ttf); no unsupported glyph fallback is used."
        )
    return None, "DejaVu Sans"


def _write_srt(scenes: list[dict[str, Any]], durations: list[float], path: Path) -> None:
    def stamp(seconds: float) -> str:
        milliseconds = round(seconds * 1000)
        hours, milliseconds = divmod(milliseconds, 3_600_000)
        minutes, milliseconds = divmod(milliseconds, 60_000)
        whole, milliseconds = divmod(milliseconds, 1000)
        return f"{hours:02d}:{minutes:02d}:{whole:02d},{milliseconds:03d}"

    blocks: list[str] = []
    timeline = 0.0
    index = 1
    for scene, duration in zip(scenes, durations):
        dialogue = scene["dialogues"]
        dialogue_window = max(0.5, duration - 4.0) if scene.get("ending") else duration
        if dialogue:
            weights = [max(1, len(item["text"])) for item in dialogue]
            total_weight = sum(weights)
            cursor = 0.0
            for item, weight in zip(dialogue, weights):
                span = dialogue_window * weight / total_weight
                start = timeline + cursor
                end = timeline + cursor + span
                caption = f"{item['speaker']}: {item['text']}"
                blocks.append(f"{index}\n{stamp(start)} --> {stamp(end)}\n{caption}\n")
                index += 1
                cursor += span
        if scene.get("ending"):
            ending = scene["ending"]
            start = timeline + max(0.0, duration - 4.0)
            caption = f"{ending['quote']}\n{ending['brand']}"
            blocks.append(f"{index}\n{stamp(start)} --> {stamp(timeline + duration)}\n{caption}\n")
            index += 1
        timeline += duration
    path.write_text("\n".join(blocks), encoding="utf-8")


def _build_narration_mix(
    scenes: list[dict[str, Any]], durations: list[float], audio_dir: Path, output: Path,
) -> Path | None:
    audio_files = [audio_dir / f"scene_{scene['scene_number']}.wav" for scene in scenes]
    present = [(index, path) for index, path in enumerate(audio_files) if path.is_file()]
    if not present:
        return None
    command = ["ffmpeg", "-hide_banner", "-y"]
    for _, path in present:
        command.extend(["-i", str(path)])
    filters: list[str] = []
    labels: list[str] = []
    for input_index, (scene_index, _) in enumerate(present):
        delay_ms = round(float(scenes[scene_index]["start_sec"]) * 1000)
        label = f"voice{input_index}"
        filters.append(
            f"[{input_index}:a]aresample=48000,apad,atrim=duration={durations[scene_index]:.6f},"
            f"adelay={delay_ms}|{delay_ms}[{label}]"
        )
        labels.append(f"[{label}]")
    total = max(float(scene["end_sec"]) for scene in scenes)
    filters.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:dropout_transition=0,"
        f"apad,atrim=duration={total:.6f}[mixed]"
    )
    command.extend([
        "-filter_complex", ";".join(filters), "-map", "[mixed]",
        "-c:a", "pcm_s16le", str(output),
    ])
    _run(command)
    if not output.is_file() or output.stat().st_size == 0:
        raise ScriptPipelineError("FFmpeg did not create the combined dialogue track")
    return output



def _resolve_dynamic_scene_timeline(
    scenes: list[dict[str, Any]], audio_dir: Path,
) -> list[float]:
    """Resolve timing from explicit ranges, actual audio, or content word count."""
    cursor = 0.0
    durations: list[float] = []
    for scene in scenes:
        audio = audio_dir / f"scene_{scene['scene_number']}.wav"
        if scene.get("has_explicit_timing"):
            duration = float(scene["duration_sec"])
            start = float(scene["start_sec"])
            if start < cursor - 1e-6:
                raise ScriptPipelineError(f"scene {scene['scene_number']} overlaps the preceding scene")
            source = "script_range"
        elif audio.is_file():
            duration = probe_duration(audio)
            start = cursor
            source = "scene_audio"
        else:
            words = sum(len(item["text"].split()) for item in scene.get("dialogues", []))
            if words:
                duration = words / 2.5
                source = "dialogue_word_estimate"
            else:
                words = len((scene.get("visual") or scene.get("title") or "").split())
                if not words:
                    raise ScriptPipelineError(
                        f"scene {scene['scene_number']} needs a time range, dialogue, or audio"
                    )
                duration = words / 2.0
                source = "visual_word_estimate"
            start = cursor
        if duration <= 0:
            raise ScriptPipelineError(f"scene {scene['scene_number']} duration must be positive")
        scene["start_sec"] = round(start, 6)
        scene["end_sec"] = round(start + duration, 6)
        scene["duration_sec"] = round(duration, 6)
        scene["timing_source"] = source
        durations.append(duration)
        cursor = start + duration
    return durations


def build_clip_pipeline(
    raw_script: str,
    output_dir: str | Path,
    *,
    clips_dir: str | Path | None = None,
    audio_dir: str | Path | None = None,
    fps: int = FPS,
) -> dict[str, Any]:
    """Assemble N authored scene clips; never fabricate missing media."""
    if fps != 60:
        raise ScriptPipelineError("final clip assembly requires native 60 FPS")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ScriptPipelineError("FFmpeg and ffprobe are required")
    scenes = parse_script(raw_script)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    clip_root = Path(clips_dir).resolve() if clips_dir else out / "clips"
    audio_root = Path(audio_dir).resolve() if audio_dir else out / "audio"
    durations = _resolve_dynamic_scene_timeline(scenes, audio_root)
    clips = []
    for scene in scenes:
        path = clip_root / f"scene_{scene['scene_number']}.mp4"
        if not path.is_file() or path.stat().st_size == 0:
            raise ScriptPipelineError(f"required scene clip missing or empty: {path}")
        clips.append(path)

    inputs, filters, labels = [], [], []
    cursor = 0.0
    clip_input_index = 0
    for scene, path, duration in zip(scenes, clips, durations):
        start = float(scene["start_sec"])
        if start > cursor + 1e-6:
            gap = start - cursor
            gap_label = f"gap{len(labels)}"
            filters.append(
                f"color=c=black:s={WIDTH}x{HEIGHT}:r=60:d={gap:.6f},"
                f"format=yuv420p[{gap_label}]"
            )
            labels.append(f"[{gap_label}]")
        inputs.extend(["-i", str(path)])
        label = f"v{clip_input_index}"
        filters.append(
            f"[{clip_input_index}:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60,"
            f"tpad=stop_mode=clone:stop_duration={duration:.6f},"
            f"trim=duration={duration:.6f},setpts=PTS-STARTPTS[{label}]"
        )
        labels.append(f"[{label}]")
        clip_input_index += 1
        cursor = float(scene["end_sec"])
    filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=1:a=0[vout]")
    silent = out / "assembled_silent.mp4"
    _run([
        "ffmpeg", "-hide_banner", "-y", *inputs, "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-an", "-c:v", "libx264", "-preset", "medium",
        "-crf", "18", "-r", "60", "-pix_fmt", "yuv420p", "-movflags",
        "+faststart", str(silent),
    ])
    narration = _build_narration_mix(scenes, durations, audio_root, out / "dialogue_mix.wav")
    final = out / "final_untraced.mp4"
    mux = ["ffmpeg", "-hide_banner", "-y", "-i", str(silent)]
    if narration:
        mux += ["-i", str(narration), "-map", "0:v:0", "-map", "1:a:0"]
    else:
        mux += ["-map", "0:v:0"]
    mux += ["-c:v", "copy"]
    if narration:
        mux += ["-c:a", "aac", "-b:a", "192k"]
    mux += ["-movflags", "+faststart", str(final)]
    _run(mux)
    details = json.loads(_run([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,width,height,r_frame_rate,nb_frames",
        "-show_entries", "format=duration", "-of", "json", str(final),
    ]).stdout)
    video = next((s for s in details.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in details.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not video or (int(video.get("width", 0)), int(video.get("height", 0)),
                     video.get("r_frame_rate")) != (WIDTH, HEIGHT, "60/1"):
        raise ScriptPipelineError(f"final MP4 failed 1080x1920/60fps validation: {video}")
    expected = max(float(scene["end_sec"]) for scene in scenes)
    actual = float(details["format"]["duration"])
    if abs(actual - expected) > max(0.15, expected * 0.01):
        raise ScriptPipelineError(f"duration mismatch: planned {expected:.3f}s, got {actual:.3f}s")
    if not final.is_file() or final.stat().st_size == 0:
        raise ScriptPipelineError("final MP4 is missing or empty")
    plan = {"resolution": f"{WIDTH}x{HEIGHT}", "fps": 60,
            "scene_count": len(scenes), "duration_seconds": round(expected, 3),
            "scenes": scenes}
    plan_path = out / "scenes_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "video": str(final), "scene_plan": str(plan_path), "scene_count": len(scenes),
        "duration_seconds": actual, "width": WIDTH, "height": HEIGHT, "fps": "60/1",
        "audio_included": audio is not None,
        "scenes": [{"number": s["scene_number"], "duration": d,
                    "timing_source": s["timing_source"]} for s, d in zip(scenes, durations)],
    }


def build_pipeline(
    raw_script: str,
    output_dir: str | Path,
    *,
    audio_dir: str | Path | None = None,
    subtitle_font: str | Path | None = None,
    background_music: str | Path | None = None,
    ambience: str | Path | None = None,
    fps: int = FPS,
) -> dict[str, Any]:
    """Parse a script, reuse the authored six-beat scene builder, render and mux MP4."""
    if fps != FPS:
        raise ScriptPipelineError("Pratu/Rutuja production pipeline is locked to native 60 FPS")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ScriptPipelineError("FFmpeg and ffprobe are required for final MP4 assembly")
    scenes = parse_script(raw_script)
    clip_root = Path(output_dir).resolve() / "clips"
    if clip_root.is_dir():
        return build_clip_pipeline(
            raw_script, output_dir, clips_dir=clip_root,
            audio_dir=audio_dir, fps=fps,
        )
    if len(scenes) != 6:
        raise ScriptPipelineError("the Pratu/Rutuja scene template requires exactly six scenes")
    if [scene["scene_number"] for scene in scenes] != [1, 2, 3, 4, 5, 6]:
        raise ScriptPipelineError("scene numbers must be 1 through 6 in chronological order")
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    font_path, font_name = _subtitle_font(raw_script, subtitle_font)

    durations: list[float] = []
    audio_root = Path(audio_dir).resolve() if audio_dir else out / "audio"
    for scene in scenes:
        duration = scene["duration_sec"]
        audio_path = audio_root / f"scene_{scene['scene_number']}.wav"
        if audio_path.is_file():
            duration = max(duration, probe_duration(audio_path))
        durations.append(duration)

    project_path = build_project(out)
    project = json.loads(project_path.read_text(encoding="utf-8"))
    for index, (scene, parsed, new_duration, old_duration) in enumerate(
        zip(project["scenes"], scenes, durations, DURATIONS)
    ):
        factor = new_duration / old_duration
        _scale_keyframe_times(scene, factor)
        scene["duration"] = round(new_duration, 6)
        scene["subtitle"] = False
        scene["dialogue"] = ""
        scene["script_scene"] = {
            "scene_number": parsed["scene_number"],
            "title": parsed["title"],
            "visual": parsed["visual"],
            "visual_prompt": parsed["visual_prompt"],
            "dialogues": parsed["dialogues"],
            "audio": f"audio/scene_{parsed['scene_number']}.wav",
            "audio_duration_seconds": new_duration,
        }
    project["fps"] = FPS
    project["subtitle_metadata"] = {
        "format": "SRT sidecar plus FFmpeg burn-in",
        "font_family": font_name,
        "marathi_font_required": bool(re.search(r"[\u0900-\u097f]", raw_script)),
    }
    project_path.write_text(json.dumps(project, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    plan = {
        "title": project["title"],
        "resolution": f"{WIDTH}x{HEIGHT}",
        "fps": FPS,
        "duration_seconds": round(sum(durations), 3),
        "ending": scenes[-1]["ending"],
        "scenes": scenes,
    }
    plan_path = out / "scenes_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    srt_path = out / "subtitles.srt"
    _write_srt(scenes, durations, srt_path)

    frames_dir = out / "frames"
    render_info = render_project(project_path, frames_dir, aspect="9:16", fps=FPS)
    expected_frames = round(sum(durations) * FPS)
    if render_info["frames"] != expected_frames:
        raise ScriptPipelineError(
            f"frame count mismatch: expected {expected_frames}, got {render_info['frames']}"
        )

    narration = _build_narration_mix(
        scenes, durations, audio_root, out / "dialogue_mix.wav"
    )
    silent_video = out / "video_without_subtitles.mp4"
    encode_video(
        frames_dir,
        silent_video,
        fps=FPS,
        narration=narration,
        background_music=background_music,
        ambience=ambience,
    )
    final_video = out / "final_pratu_rutuja.mp4"
    if srt_path.stat().st_size:
        force_style = (
            f"FontName={font_name},FontSize=22,Outline=2,Shadow=1,"
            "Alignment=2,MarginV=90,PrimaryColour=&H00FFFFFF,"
            "OutlineColour=&H00101010"
        )
        _run([
            "ffmpeg", "-hide_banner", "-y", "-i", str(silent_video),
            "-vf", (f"subtitles=filename='{srt_path.name}':fontsdir='{font_path.parent.as_posix()}':force_style='{force_style}'" if font_path else f"subtitles=filename='{srt_path.name}':force_style='{force_style}'"),
            "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-c:a", "copy", "-movflags", "+faststart", str(final_video),
        ], cwd=out)
    else:
        shutil.copyfile(silent_video, final_video)

    probe = _run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,nb_frames",
        "-show_entries", "format=duration", "-of", "json", str(final_video),
    ])
    details = json.loads(probe.stdout)
    stream = details["streams"][0]
    result = {
        "project": str(project_path),
        "scene_plan": str(plan_path),
        "subtitles": str(srt_path),
        "video": str(final_video),
        "duration_seconds": float(details["format"]["duration"]),
        "width": int(stream["width"]),
        "height": int(stream["height"]),
        "fps": stream["r_frame_rate"],
        "frames": int(stream["nb_frames"]) if stream.get("nb_frames", "").isdigit() else expected_frames,
        "audio_included": any((narration, background_music, ambience)),
        "subtitle_burned_in": srt_path.stat().st_size > 0,
        "render": render_info,
    }
    if (result["width"], result["height"], result["fps"]) != (1080, 1920, "60/1"):
        raise ScriptPipelineError(f"final video failed format validation: {result}")
    if not final_video.is_file() or final_video.stat().st_size == 0:
        raise ScriptPipelineError("final MP4 is missing or empty")
    return result
