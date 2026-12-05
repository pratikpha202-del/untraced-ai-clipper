"""Reusable, fail-closed job runner for prepared UNTRACED anime projects.

This orchestrates the owned local rig renderer. It does not invent character art:
transparent separated rig parts and scene backgrounds must already exist. It
validates inputs before rendering and probes the resulting MP4 before success.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from services.dialogue_audio import DialogueAudioPipeline

from services.local_2d_video_provider import Local2DVideoProvider


class AnimeProductionError(RuntimeError):
    """Raised when an anime production job cannot safely proceed."""


def _asset_path(root: Path, value: str, label: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise AnimeProductionError(f"{label} must be a non-empty relative asset path")
    candidate = (root / value).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise AnimeProductionError(f"{label} escapes the project assets directory") from exc
    if not candidate.is_file():
        raise AnimeProductionError(f"{label} asset not found: {value}")
    return candidate


def _validate_transparent_part(path: Path, label: str) -> None:
    try:
        from PIL import Image
        with Image.open(path) as image:
            if image.format != "PNG":
                raise AnimeProductionError(f"{label} must be a PNG with transparency")
            if "A" not in image.getbands():
                raise AnimeProductionError(f"{label} PNG has no alpha channel")
            alpha = image.getchannel("A")
            if alpha.getextrema() == (255, 255):
                raise AnimeProductionError(f"{label} PNG is fully opaque; separated transparent parts are required")
    except AnimeProductionError:
        raise
    except Exception as exc:
        raise AnimeProductionError(f"{label} is not a readable PNG: {path.name}") from exc


def validate_production_assets(
    animation_plan: dict[str, Any],
    *,
    assets_dir: str | Path,
    scene_backgrounds: dict[str, str],
    character_rigs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Check every background and every separated rig-part file before rendering."""
    root = Path(assets_dir).expanduser().resolve()
    if not root.is_dir():
        raise AnimeProductionError(f"assets directory not found: {root}")
    scenes = animation_plan.get("scenes") if isinstance(animation_plan, dict) else None
    characters = animation_plan.get("characters") if isinstance(animation_plan, dict) else None
    if not isinstance(scenes, list) or not scenes:
        raise AnimeProductionError("animation plan must contain scenes")
    if not isinstance(characters, dict) or not characters:
        raise AnimeProductionError("animation plan must contain characters")
    if not isinstance(scene_backgrounds, dict) or not isinstance(character_rigs, dict):
        raise AnimeProductionError("background and character rig registries must be objects")

    backgrounds_checked: list[str] = []
    for scene in scenes:
        scene_id = str(scene.get("id", ""))
        path = _asset_path(root, scene_backgrounds.get(scene_id), f"{scene_id} background")
        backgrounds_checked.append(scene_id)
    used_ids = {character_id for scene in scenes for character_id in scene.get("character_ids", [])}
    rigs_checked: list[str] = []
    for character_id in sorted(used_ids):
        definition = character_rigs.get(character_id)
        if not isinstance(definition, dict) or not isinstance(definition.get("rig"), list):
            raise AnimeProductionError(f"character {character_id} has no prepared separated rig")
        for part in definition["rig"]:
            if not isinstance(part, dict):
                raise AnimeProductionError(f"character {character_id} contains an invalid rig part")
            part_id = str(part.get("id", "unnamed part"))
            path = _asset_path(root, part.get("asset"), f"{character_id}/{part_id}")
            _validate_transparent_part(path, f"{character_id}/{part_id}")
        rigs_checked.append(character_id)
    return {
        "assets_root": str(root),
        "background_scenes_checked": backgrounds_checked,
        "character_rigs_checked": rigs_checked,
        "transparent_parts_checked": sum(len(character_rigs[item]["rig"]) for item in rigs_checked),
    }


def _probe_video(path: Path) -> dict[str, Any]:
    if shutil.which("ffprobe") is None:
        raise AnimeProductionError("ffprobe is required to validate the rendered MP4")
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries",
            "format=duration:stream=codec_type,width,height",
            "-of", "json", str(path),
        ],
        check=True, capture_output=True, text=True,
    )
    try:
        data = json.loads(result.stdout)
        duration = float(data["format"]["duration"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise AnimeProductionError("ffprobe returned incomplete MP4 metadata") from exc
    streams = data.get("streams") or []
    video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
    if not video_streams:
        raise AnimeProductionError("render output contains no video stream")
    return {
        "duration_seconds": duration,
        "width": int(video_streams[0].get("width", 0)),
        "height": int(video_streams[0].get("height", 0)),
        "has_audio": any(stream.get("codec_type") == "audio" for stream in streams),
    }


def _mux_audio(video_path: Path, audio_file: str | Path, duration_seconds: float) -> None:
    """Mux a supplied narration/music track into the rendered MP4 without re-encoding video."""
    audio_path = Path(audio_file).expanduser().resolve()
    if not audio_path.is_file():
        raise AnimeProductionError(f"audio file not found: {audio_path}")
    if audio_path == video_path.resolve():
        raise AnimeProductionError("audio input cannot be the rendered video itself")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise AnimeProductionError("ffmpeg is required to mux narration or music into the rendered MP4")

    temporary_output = video_path.with_name(f".{video_path.stem}.audio-mux{video_path.suffix}")
    try:
        subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(video_path), "-i", str(audio_path),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-af", "apad", "-t", f"{duration_seconds:.3f}",
                "-movflags", "+faststart", str(temporary_output),
            ],
            check=True, capture_output=True, text=True,
        )
        if not temporary_output.is_file() or temporary_output.stat().st_size <= 0:
            raise AnimeProductionError("ffmpeg completed but did not create an audio-muxed MP4")
        temporary_output.replace(video_path)
    except AnimeProductionError:
        raise
    except Exception as exc:
        raise AnimeProductionError(f"could not mux supplied audio into MP4: {exc}") from exc
    finally:
        temporary_output.unlink(missing_ok=True)


class AnimeProductionJob:
    """Single reusable entry point: preflight -> local render -> MP4 validation."""

    def __init__(self, provider: Any | None = None) -> None:
        self.provider = provider or Local2DVideoProvider()

    def run(
        self,
        animation_plan: dict[str, Any],
        *,
        assets_dir: str | Path,
        scene_backgrounds: dict[str, str],
        character_rigs: dict[str, dict[str, Any]],
        output_file: str | Path,
        audio_file: str | Path | None = None,
        dialogue: list[dict[str, Any]] | None = None,
        voice_profiles: dict[str, Any] | None = None,
        synthesizer: Callable[[str, str, str, Path], Any] | None = None,
        talking_scene_provider: Any | None = None,
        talking_scene_config: dict[str, dict[str, Any]] | None = None,
        fps: int = 24,
    ) -> dict[str, Any]:
        if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 60:
            raise AnimeProductionError("fps must be an integer between 1 and 60")
        from services.animation_pipeline import validate_animation_project
        try:
            checked = validate_animation_project(animation_plan)
        except Exception as exc:
            raise AnimeProductionError(f"animation plan validation failed: {exc}") from exc

        assets = validate_production_assets(
            checked, assets_dir=assets_dir,
            scene_backgrounds=scene_backgrounds,
            character_rigs=character_rigs,
        )
        target = Path(output_file).expanduser().resolve()
        if audio_file is not None and not Path(audio_file).expanduser().is_file():
            raise AnimeProductionError(f"audio file not found: {audio_file}")
        if dialogue is not None:
            if not isinstance(dialogue, list) or not dialogue:
                raise AnimeProductionError("dialogue must be a non-empty list when supplied")
            if not isinstance(voice_profiles, dict):
                raise AnimeProductionError("voice_profiles is required when dialogue is supplied")
            if not callable(synthesizer):
                raise AnimeProductionError("a local synthesizer callable is required when dialogue is supplied")
        if talking_scene_config is not None and not isinstance(talking_scene_config, dict):
            raise AnimeProductionError("talking_scene_config must be an object keyed by scene ID")
        if talking_scene_provider is None and talking_scene_config:
            raise AnimeProductionError("talking_scene_provider is required when talking_scene_config is supplied")
        if talking_scene_provider is not None:
            if not talking_scene_config:
                raise AnimeProductionError("talking_scene_config is required when a talking_scene_provider is supplied")
            if dialogue is None:
                raise AnimeProductionError("dialogue and a local synthesizer are required for talking-scene routing")

        target.parent.mkdir(parents=True, exist_ok=True)
        expected_duration = sum(float(scene["duration_seconds"]) for scene in checked["scenes"])
        audio_status = "not_provided"
        dialogue_manifest = None
        dialogue_timeline_for_talking = None
        with tempfile.TemporaryDirectory(prefix="untraced-audio-", dir=target.parent) as temp_dir:
            audio_to_mux = Path(audio_file).expanduser().resolve() if audio_file is not None else None
            if dialogue is not None:
                dialogue_path = Path(temp_dir) / "dialogue_timeline.wav"
                try:
                    dialogue_manifest = DialogueAudioPipeline(synthesizer).render(
                        dialogue,
                        voice_profiles=voice_profiles or {},
                        output_file=dialogue_path,
                        duration_seconds=expected_duration,
                    )
                except Exception as exc:
                    raise AnimeProductionError(f"dialogue audio generation failed: {exc}") from exc
                audio_to_mux = dialogue_path
                dialogue_timeline_for_talking = dialogue_path
                audio_status = "dialogue_rendered"

                if audio_file is not None:
                    combined_path = Path(temp_dir) / "dialogue_plus_backing.wav"
                    ffmpeg = shutil.which("ffmpeg")
                    if ffmpeg is None:
                        raise AnimeProductionError("ffmpeg is required to mix dialogue with the supplied backing audio")
                    try:
                        subprocess.run(
                            [
                                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                                "-i", str(dialogue_path), "-i", str(audio_file),
                                "-filter_complex",
                                "[0:a]aresample=24000,volume=1.0[d];"
                                "[1:a]aresample=24000,volume=0.22,apad,atrim=duration="
                                f"{expected_duration:.6f}[b];"
                                "[d][b]amix=inputs=2:duration=longest:normalize=0,"
                                f"apad,atrim=duration={expected_duration:.6f}[mix]",
                                "-map", "[mix]", "-ar", "24000", "-ac", "1",
                                "-c:a", "pcm_s16le", str(combined_path),
                            ],
                            check=True, capture_output=True, text=True,
                        )
                    except Exception as exc:
                        raise AnimeProductionError(f"could not mix dialogue and backing audio: {exc}") from exc
                    if not combined_path.is_file() or combined_path.stat().st_size <= 44:
                        raise AnimeProductionError("FFmpeg did not create the dialogue/backing mix")
                    audio_to_mux = combined_path
                    audio_status = "dialogue_and_backing_mixed"
            elif audio_file is not None:
                audio_status = "supplied_audio"

            render_provider = self.provider
            if talking_scene_provider is not None:
                from services.hybrid_anime_scene_provider import HybridAnimeSceneProvider
                render_provider = HybridAnimeSceneProvider(
                    local_provider=self.provider,
                    talking_scene_provider=talking_scene_provider,
                    talking_scene_config=talking_scene_config or {},
                    assets_dir=assets_dir,
                    dialogue_audio_file=dialogue_timeline_for_talking,
                    dialogue=dialogue,
                    fps=fps,
                )
            render = render_provider.generate_from_scene_plan(
                checked,
                assets_dir=str(Path(assets_dir).expanduser().resolve()),
                scene_backgrounds=scene_backgrounds,
                character_rigs=character_rigs,
                output_file=str(target),
                fps=fps,
            )
            if not target.is_file() or target.stat().st_size <= 0:
                raise AnimeProductionError("local renderer reported completion but no MP4 was created")
            media = _probe_video(target)
            if audio_to_mux is not None:
                _mux_audio(target, audio_to_mux, media["duration_seconds"])
                media = _probe_video(target)
                if not media["has_audio"]:
                    raise AnimeProductionError("audio mux step completed but the final MP4 has no audio stream")
                if dialogue is None:
                    audio_status = "muxed"
                else:
                    audio_status += "_muxed"

        tolerance = max(0.75, expected_duration * 0.03)
        if abs(media["duration_seconds"] - expected_duration) > tolerance:
            raise AnimeProductionError(
                f"render duration mismatch: expected about {expected_duration:.2f}s, "
                f"got {media['duration_seconds']:.2f}s"
            )
        notes = [
            "This validates the local MP4 container, video stream and duration.",
            "Visual motion, character identity, lip-sync and audio quality still require independent review.",
            "Dialogue audio is synthesized by the injected local TTS backend; no hosted TTS service is called by this runner.",
            "Accurate phoneme/viseme lip-sync remains a separate stage.",
        ]
        if dialogue is None and audio_file is None:
            notes.append("No audio was supplied; the rendered MP4 is silent.")
        return {
            "status": "rendered_video",
            "quality_review": "required",
            "project_title": checked["title"],
            "scene_count": len(checked["scenes"]),
            "expected_duration_seconds": expected_duration,
            "output_file": str(target),
            "file_size_bytes": target.stat().st_size,
            "assets": assets,
            "media": media,
            "audio_status": audio_status,
            "dialogue": dialogue_manifest,
            "render": render,
            "notes": notes,
        }
