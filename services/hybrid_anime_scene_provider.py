"""Route selected dialogue close-ups through ComfyUI and other shots locally.

The router is opt-in. It keeps action/wide shots on the owned local rig renderer,
uses the audio-driven provider only for explicitly configured single-character
scenes, then normalizes and concatenates the clips in authored scene order.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class HybridSceneRoutingError(RuntimeError):
    """Raised when a mixed local/talking-scene render cannot be assembled."""


def _safe_asset(root: Path, relative: str, label: str) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise HybridSceneRoutingError(f"{label} must be a non-empty relative asset path")
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise HybridSceneRoutingError(f"{label} escapes the project assets directory") from exc
    if not candidate.is_file():
        raise HybridSceneRoutingError(f"{label} not found: {relative}")
    return candidate


def _run_ffmpeg(command: list[str], label: str) -> None:
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", None) or getattr(exc, "stdout", None) or str(exc)
        raise HybridSceneRoutingError(f"{label} failed: {str(detail).strip()}") from exc


class HybridAnimeSceneProvider:
    """Scene router implementing local action shots + opt-in audio-driven close-ups.

    talking_scene_config maps scene IDs to:
      {"reference_image": "relative/path/to/character.png", "prompt": "optional prompt"}

    Dialogue line start_seconds values are episode-relative. A talking scene must
    contain dialogue for exactly its one visible character. The audio crop is taken
    from the already-synthesized dialogue-only master, so TTS is not run twice.
    """

    def __init__(
        self,
        *,
        local_provider: Any,
        talking_scene_provider: Any,
        talking_scene_config: dict[str, dict[str, Any]],
        assets_dir: str | Path,
        dialogue_audio_file: str | Path | None,
        dialogue: list[dict[str, Any]] | None,
        fps: int,
    ) -> None:
        self.local_provider = local_provider
        self.talking_scene_provider = talking_scene_provider
        self.talking_scene_config = dict(talking_scene_config)
        self.assets_dir = Path(assets_dir).expanduser().resolve()
        self.dialogue_audio_file = (
            Path(dialogue_audio_file).expanduser().resolve()
            if dialogue_audio_file is not None else None
        )
        self.dialogue = list(dialogue or [])
        self.fps = fps

    def generate_from_scene_plan(
        self,
        animation_plan: dict[str, Any],
        *,
        assets_dir: str,
        scene_backgrounds: dict[str, str],
        character_rigs: dict[str, dict[str, Any]],
        output_file: str,
        fps: int = 24,
    ) -> dict[str, Any]:
        root = Path(assets_dir).expanduser().resolve()
        if root != self.assets_dir:
            raise HybridSceneRoutingError("hybrid router assets_dir changed after configuration")
        scenes = animation_plan.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            raise HybridSceneRoutingError("animation plan must contain scenes")
        scene_ids = {str(scene.get("id", "")) for scene in scenes}
        unknown = sorted(set(self.talking_scene_config) - scene_ids)
        if unknown:
            raise HybridSceneRoutingError(
                "talking_scene_config references unknown scenes: " + ", ".join(unknown)
            )
        if self.talking_scene_config and (
            self.dialogue_audio_file is None or not self.dialogue_audio_file.is_file()
        ):
            raise HybridSceneRoutingError(
                "talking-scene routing requires the synthesized dialogue-only audio timeline"
            )

        # Preflight every opted-in scene before rendering any clip. A bad route
        # must not leave a partially rendered episode behind.
        preflight_start = 0.0
        for scene in scenes:
            scene_id = str(scene["id"])
            duration = float(scene["duration_seconds"])
            if scene_id in self.talking_scene_config:
                config = self.talking_scene_config[scene_id]
                if not isinstance(config, dict):
                    raise HybridSceneRoutingError(f"{scene_id} talking-scene config must be an object")
                character_ids = scene.get("character_ids") or []
                if len(character_ids) != 1:
                    raise HybridSceneRoutingError(
                        f"{scene_id} talking close-up must contain exactly one character"
                    )
                character_id = character_ids[0]
                scene_lines = [
                    line for line in self.dialogue
                    if preflight_start <= float(line.get("start_seconds", 0)) < preflight_start + duration
                ]
                if not scene_lines:
                    raise HybridSceneRoutingError(f"{scene_id} has no dialogue")
                if any(str(line.get("character_id", "")) != character_id for line in scene_lines):
                    raise HybridSceneRoutingError(
                        f"{scene_id} contains dialogue from a character other than {character_id}; "
                        "a single-reference talking shot cannot lip-sync multiple speakers"
                    )
                _safe_asset(root, config.get("reference_image"), f"{scene_id} character reference image")
            preflight_start += duration

        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise HybridSceneRoutingError("ffmpeg is required to assemble hybrid scene clips")

        aspect = str(animation_plan.get("aspect_ratio", "9:16"))
        dimensions = {"9:16": (1080, 1920), "16:9": (1920, 1080)}.get(aspect)
        if dimensions is None:
            raise HybridSceneRoutingError(f"unsupported hybrid output aspect ratio: {aspect}")
        width, height = dimensions
        target = Path(output_file).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        rendered_scenes: list[dict[str, Any]] = []
        scene_start = 0.0

        with tempfile.TemporaryDirectory(prefix="untraced-hybrid-", dir=target.parent) as temp:
            work = Path(temp)
            normalized_clips: list[Path] = []
            for index, scene in enumerate(scenes, start=1):
                scene_id = str(scene["id"])
                duration = float(scene["duration_seconds"])
                raw_clip = work / f"scene_{index:04d}_raw.mp4"
                if scene_id in self.talking_scene_config:
                    config = self.talking_scene_config[scene_id]
                    if not isinstance(config, dict):
                        raise HybridSceneRoutingError(f"{scene_id} talking-scene config must be an object")
                    character_ids = scene.get("character_ids") or []
                    if len(character_ids) != 1:
                        raise HybridSceneRoutingError(
                            f"{scene_id} talking close-up must contain exactly one character"
                        )
                    character_id = character_ids[0]
                    scene_lines = [
                        line for line in self.dialogue
                        if scene_start <= float(line.get("start_seconds", 0)) < scene_start + duration
                    ]
                    if not scene_lines:
                        raise HybridSceneRoutingError(f"{scene_id} has no dialogue")
                    if any(str(line.get("character_id", "")) != character_id for line in scene_lines):
                        raise HybridSceneRoutingError(
                            f"{scene_id} contains dialogue from a character other than {character_id}; "
                            "a single-reference talking shot cannot lip-sync multiple speakers"
                        )
                    lines = scene_lines
                    reference = _safe_asset(
                        root, config.get("reference_image"),
                        f"{scene_id} character reference image",
                    )
                    scene_audio = work / f"scene_{index:04d}_dialogue.wav"
                    _run_ffmpeg([
                        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", f"{scene_start:.6f}", "-i", str(self.dialogue_audio_file),
                        "-t", f"{duration:.6f}", "-af",
                        f"apad,atrim=duration={duration:.6f}",
                        "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
                        str(scene_audio),
                    ], f"{scene_id} dialogue audio crop")
                    result = self.talking_scene_provider.generate(
                        reference_image=reference,
                        audio_file=scene_audio,
                        output_file=raw_clip,
                        scene_prompt=str(config.get("prompt", "")),
                    )
                    route = {
                        "scene_id": scene_id,
                        "provider": "comfyui_audio_driven",
                        "character_id": character_id,
                        "result": result,
                    }
                else:
                    single_scene_plan = dict(animation_plan)
                    single_scene_plan["scenes"] = [scene]
                    result = self.local_provider.generate_from_scene_plan(
                        single_scene_plan,
                        assets_dir=str(root),
                        scene_backgrounds=scene_backgrounds,
                        character_rigs=character_rigs,
                        output_file=str(raw_clip),
                        fps=fps,
                    )
                    route = {
                        "scene_id": scene_id,
                        "provider": result.get("provider", "local_2d"),
                        "result": result,
                    }
                if not raw_clip.is_file() or raw_clip.stat().st_size <= 0:
                    raise HybridSceneRoutingError(f"{scene_id} provider did not create a video clip")

                normalized = work / f"scene_{index:04d}_normalized.mp4"
                _run_ffmpeg([
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(raw_clip), "-an",
                    "-vf",
                    f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                    f"tpad=stop_mode=clone:stop_duration={duration:.6f},"
                    f"format=yuv420p,trim=duration={duration:.6f},setpts=PTS-STARTPTS",
                    "-t", f"{duration:.6f}", "-c:v", "libx264", "-crf", "18",
                    "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags",
                    "+faststart", str(normalized),
                ], f"{scene_id} video normalization")
                if not normalized.is_file() or normalized.stat().st_size <= 0:
                    raise HybridSceneRoutingError(f"{scene_id} normalization produced no MP4")
                normalized_clips.append(normalized)
                rendered_scenes.append(route)
                scene_start += duration

            concat_list = work / "concat.txt"
            entries = []
            for clip in normalized_clips:
                escaped = str(clip).replace("'", "'\\''")
                entries.append(f"file '{escaped}'")
            concat_list.write_text("\n".join(entries) + "\n", encoding="utf-8")
            _run_ffmpeg([
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c", "copy", "-movflags", "+faststart", str(target),
            ], "hybrid scene concatenation")

        if not target.is_file() or target.stat().st_size <= 0:
            raise HybridSceneRoutingError("hybrid renderer did not create a final MP4")
        return {
            "provider": "hybrid_scene_router",
            "status": "completed",
            "scene_count": len(rendered_scenes),
            "talking_scene_count": sum(
                item["provider"] == "comfyui_audio_driven" for item in rendered_scenes
            ),
            "scenes": rendered_scenes,
            "video_path": str(target),
            "notes": [
                "Only explicitly configured single-character dialogue scenes use the talking-scene provider.",
                "Unconfigured action, wide and multi-character scenes stay on the local rig renderer.",
                "Mixed clips are normalized to one aspect ratio, frame rate and H.264 profile before concatenation.",
                "Visual identity and lip-sync quality still require review of a real ComfyUI render.",
            ],
        }
