"""Self-hosted UNTRACED MP4 render service. No paid video SaaS or API is used."""
from __future__ import annotations

# GitHub Actions executes this file from render-runner/, while shared packages
# such as services/ live at the repository root. Keep both import roots explicit.
import os
import sys
_REPOSITORY_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

import hmac
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

import requests
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from services.video_renderer import render_slideshow
from animation_assets import safe_asset_destination, download_private_drive_character_asset, build_private_character_asset_map, attach_private_character_manifests
from brand_end_card import append_brand_end_card
from final_video_qc import run_final_video_qc
from untraced_2d_engine.engine import encode_video, render_project, _ffmpeg_subprocess_env
from untraced_2d_engine.procedural_art import build_image_less_project
from untraced_2d_engine.telegram_project_compiler import (
    TelegramProjectCompileError, compile_telegram_production_project,
)
from automatic_scene_authoring import (
    AutomaticSceneAuthoringError, prepare_automatic_owned_animation,
)
from telegram_media import telegram_file as _telegram_file
from services.automatic_lipsync import (
    AutomaticLipSyncError, apply_configured_phoneme_alignment,
    select_amplitude_lipsync_target,
)

TELEGRAM_API = "https://api.telegram.org"
app = FastAPI(title="UNTRACED Render Runner", version="1.1.0")


class RenderRequest(BaseModel):
    project: dict[str, Any]
    chat_id: int
    callback_ref: str = Field(min_length=8, max_length=32)
    aspect: str = "16:9"
    # When present, render this authored 2D rig project instead of still images.
    animation_project: dict[str, Any] | None = None
    # Relative asset path -> Telegram file_id (transparent rig parts/backgrounds).
    animation_assets: dict[str, str] | None = None
    # Relative asset path -> private Drive checkpoint identity and SHA-256.
    animation_drive_assets: dict[str, dict[str, str]] | None = None
    # Legacy still-image slideshow is disabled unless explicitly enabled for a test/demo.
    allow_legacy_slideshow: bool = False


def _authorized(value: str | None) -> bool:
    expected = os.getenv("RENDER_RUNNER_TOKEN", "")
    return bool(expected and value and hmac.compare_digest(value, expected))



def _probe_media_duration_seconds(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env(),
    )
    duration = float(result.stdout.strip())
    if duration <= 0:
        raise ValueError("Rendered narration/dialogue audio has no positive duration.")
    return duration


def _apply_dialogue_speaker_mouth_tracks(animation_project: dict[str, Any], voice: dict[str, Any]) -> int:
    """Apply each character's own measured dialogue interval to that character's mouth rig."""
    segments = voice.get("dialogue_timeline") if isinstance(voice, dict) else None
    if not isinstance(segments, list) or not segments:
        return 0
    elapsed = 0.0
    applied = 0
    for scene in animation_project.get("scenes") or []:
        try:
            duration = float(scene.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0:
            continue
        for sprite in scene.get("sprites") or []:
            character_id = str(sprite.get("character_id") or "")
            definition = (animation_project.get("characters") or {}).get(character_id) or {}
            rig = definition.get("rig") or []
            mouth = next((part for part in rig if isinstance(part, dict)
                          and str(part.get("id", "")).lower() in {"mouth", "lips"}), None)
            states = mouth.get("states") if isinstance(mouth, dict) else None
            if not isinstance(states, dict) or not {"closed", "open"}.issubset(states):
                continue
            events = []
            for segment in segments:
                if not isinstance(segment, dict) or str(segment.get("character_id") or "") != character_id:
                    continue
                try:
                    start = float(segment.get("start_seconds"))
                    end = float(segment.get("end_seconds") or (start + float(segment.get("estimated_duration_seconds") or 0)))
                except (TypeError, ValueError):
                    continue
                local_start = max(0.0, start - elapsed)
                local_end = min(duration, end - elapsed)
                if local_end <= local_start:
                    continue
                span = local_end - local_start
                half_state = "half" if "half" in states else "open"
                events.append({"time": round(local_start, 4), "state": half_state})
                if span > 0.16:
                    events.append({"time": round(local_start + min(0.08, span / 3), 4), "state": "open"})
                    events.append({"time": round(local_end - min(0.08, span / 3), 4), "state": half_state})
                events.append({"time": round(local_end, 4), "state": "closed"})
            if events:
                sprite.setdefault("part_states", {})["mouth"] = sorted(
                    events, key=lambda item: item["time"]
                )
                applied += len(events)
        elapsed += duration
    return applied


def _render_owned_2d(
    token: str, animation_project: dict[str, Any], asset_file_ids: dict[str, str],
    narration_file_id: str, root: Path, aspect: str,
    private_drive_assets: dict[str, dict[str, str]] | None = None,
    project_id: str = "", user_id: str = "",
    generated_backgrounds: dict[str, bytes] | None = None,
    voice_config: dict[str, Any] | None = None,
    progress_callback: Callable[[str, str], None] | None = None,
    narration_override_path: str | Path | None = None,
) -> Path:
    """Render real rigged frames, then mux the approved narration/dialogue mix; never downgrade to a slideshow."""

    def report_stage(stage: str, status: str) -> None:
        if callable(progress_callback):
            try:
                progress_callback(stage, status)
            except Exception as exc:
                # Progress reporting must never invalidate a valid local render.
                print("Render stage callback unavailable: " + str(exc)[:180], flush=True)
    if not isinstance(animation_project.get("scenes"), list) or not animation_project["scenes"]:
        raise ValueError("animation_project must contain structured 2D scenes.")
    render_project_data = animation_project
    if generated_backgrounds:
        if not isinstance(generated_backgrounds, dict) or len(generated_backgrounds) > 1000:
            raise ValueError("Generated background asset map is invalid or too large.")
        for relative, content in generated_backgrounds.items():
            if not isinstance(content, bytes) or not content:
                raise ValueError("Generated background asset is empty: " + str(relative))
            destination = safe_asset_destination(root, str(relative))
            if len(content) > 20 * 1024 * 1024:
                raise ValueError("Generated background asset exceeds the 20 MB limit: " + str(relative))
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
    if animation_project.get("image_less_mode") is True:
        if asset_file_ids or private_drive_assets:
            raise ValueError("Image-less mode must not receive image-provider assets.")
        aspect_project = dict(animation_project)
        aspect_project["aspect_ratio"] = aspect
        render_project_data = build_image_less_project(aspect_project, root)
    else:
        telegram_assets = asset_file_ids if isinstance(asset_file_ids, dict) else {}
        drive_assets = private_drive_assets if isinstance(private_drive_assets, dict) else {}
        if not telegram_assets and not drive_assets:
            raise ValueError("Owned 2D animation requires Telegram or private Drive animation assets.")
        if len(telegram_assets) + len(drive_assets) > 250:
            raise ValueError("Animation asset count cannot exceed 250.")
        if set(telegram_assets) & set(drive_assets):
            raise ValueError("An animation asset path cannot be supplied by both Telegram and private Drive.")
        for relative, file_id in telegram_assets.items():
            if not isinstance(file_id, str) or not file_id.strip():
                raise ValueError(f"Missing Telegram file ID for animation asset: {relative}")
            _telegram_file(token, file_id, safe_asset_destination(root, relative))
        if drive_assets:
            worker_url = os.getenv("UNTRACED_WORKER_URL", "").rstrip("/")
            runner_token = os.getenv("RENDER_RUNNER_TOKEN", "")
            if not worker_url or not runner_token or not project_id or not user_id:
                raise ValueError("Private Drive animation assets require Worker URL, runner token, project ID and owner ID.")
            for relative, spec in drive_assets.items():
                if not isinstance(spec, dict):
                    raise ValueError(f"Invalid private Drive asset descriptor: {relative}")
                download_private_drive_character_asset(
                    worker_url=worker_url, token=runner_token,
                    project_id=project_id, user_id=user_id,
                    character_id=str(spec.get("character_id") or ""),
                    asset_type=str(spec.get("asset_type") or ""),
                    asset_name=str(spec.get("asset_name") or ""),
                    expected_sha256=str(spec.get("sha256") or ""),
                    destination=safe_asset_destination(root, relative),
                    session=requests,
                )
            render_project_data = attach_private_character_manifests(
                render_project_data, drive_assets, root
            )

    narration_target = root / "narration.wav"
    if narration_override_path:
        override = Path(narration_override_path).expanduser().resolve()
        if not override.is_file() or override.stat().st_size <= 44:
            raise ValueError("Local narration/dialogue mix is missing or empty.")
        if override != narration_target.resolve():
            import shutil
            shutil.copy2(override, narration_target)
        narration = narration_target
    else:
        narration = _telegram_file(token, narration_file_id, narration_target)
    dialogue_timeline = (voice_config or {}).get("dialogue_timeline") or []
    if dialogue_timeline:
        applied = _apply_dialogue_speaker_mouth_tracks(render_project_data, voice_config or {})
        print(
            "Speaker-specific mouth animation applied to "
            + str(applied) + " dialogue timing events.", flush=True,
        )
    else:
        try:
            apply_configured_phoneme_alignment(
                render_project_data, voice_config or {}, narration,
            )
        except AutomaticLipSyncError as exc:
            raise RuntimeError("Configured phoneme lip-sync could not be completed: " + str(exc)) from exc
    # When no speaker-specific dialogue timing or phoneme aligner is configured,
    # use the CPU-only narration envelope only for an explicitly safe target.
    if not dialogue_timeline and not render_project_data.get("audio_lipsync"):
        target = select_amplitude_lipsync_target(render_project_data, voice_config or {})
        if target is not None:
            render_project_data["audio_lipsync"] = {
                "asset": "narration.wav",
                "character_id": target["character_id"],
                "part_id": target["part_id"],
                "recognizer": "amplitude",
                "threshold": 0.018,
                "medium_state": "half",
                "open_threshold": 0.08,
            }
            print(
                "CPU narration-envelope lip-sync enabled for character "
                + target["character_id"], flush=True,
            )
        elif any(
            isinstance(definition, dict)
            and isinstance(definition.get("rig"), list)
            and any(
                isinstance(part, dict)
                and str(part.get("id", "")).lower() in {"mouth", "lips"}
                and {"closed", "half", "open"}.issubset(set((part.get("states") or {}).keys()))
                for part in definition["rig"]
            )
            for definition in (render_project_data.get("characters") or {}).values()
        ):
            print(
                "CPU narration-envelope lip-sync skipped: set voice.speaker_character_id "
                "when multiple eligible character mouth rigs exist.", flush=True,
            )
    # Character dialogue can run slightly longer than its initial word-count estimate.
    # Extend the final held shot to the real mixed-audio duration instead of truncating speech.
    audio_duration = _probe_media_duration_seconds(narration)
    scenes_for_timing = render_project_data.get("scenes") or []
    visual_duration = sum(float(scene.get("duration") or 0) for scene in scenes_for_timing)
    if scenes_for_timing and audio_duration > visual_duration + 0.04:
        extension = audio_duration - visual_duration
        scenes_for_timing[-1]["duration"] = round(float(scenes_for_timing[-1]["duration"]) + extension, 4)
        print("Extended final scene by " + f"{extension:.2f}s" + " to preserve the complete dialogue tail.", flush=True)

    project_path = root / "animation_project.json"
    project_path.write_text(json.dumps(render_project_data, ensure_ascii=False), encoding="utf-8")
    frames = root / "animation_frames"
    report_stage("animation_render", "running")
    try:
        result = render_project(project_path, frames, aspect=aspect)
        silent_video = root / "animation_silent.mp4"
        encode_video(frames, silent_video, fps=int(result["fps"]))
    except Exception:
        report_stage("animation_render", "failed")
        raise
    report_stage("animation_render", "completed")
    final_video = root / "animation_final.mp4"
    report_stage("compositing", "running")
    try:
        subprocess.run([
            "ffmpeg", "-hide_banner", "-y", "-i", str(silent_video), "-i", str(narration),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
            "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(final_video),
        ], check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
        if not final_video.is_file() or final_video.stat().st_size == 0:
            raise RuntimeError("2D animation render did not produce a valid narrated MP4.")
    except Exception:
        report_stage("compositing", "failed")
        raise
    report_stage("compositing", "completed")
    return final_video


def _send_video(token: str, chat_id: int, video: Path, project: dict, ref: str, aspect: str = "16:9") -> dict:
    url = f"{TELEGRAM_API}/bot{token}/sendVideo"
    variant_code = {"9:16": "916", "16:9": "169", "4:5": "45"}.get(aspect)
    if not variant_code:
        raise ValueError(f"Unsupported preview aspect: {aspect}")
    revision = int((project.get("render") or {}).get("revision") or 1)
    keyboard = {"inline_keyboard": [[
        {"text": f"Approve {aspect}", "callback_data": f"variant_approve:{ref}:{variant_code}:{revision}"},
        {"text": "Reject", "callback_data": f"variant_reject:{ref}:{variant_code}:{revision}"},
    ]]}
    with video.open("rb") as stream:
        response = requests.post(
            url,
            data={
                "chat_id": str(chat_id),
                "caption": f"UNTRACED VIDEO PREVIEW | {aspect}\n{project.get('topic', 'Your project')}\nApprove this format or reject it.",
                "supports_streaming": "true",
                "reply_markup": json.dumps(keyboard),
            },
            files={"video": (f"UNTRACED_{project.get('project_id', 'video')}.mp4", stream, "video/mp4")},
            timeout=(30, 900),
        )
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(body.get("description", "Telegram video upload failed."))
    return body["result"]


@app.get("/health")
def health():
    return {"ok": True, "service": "UNTRACED Render Runner", "renderer": "owned-2d + FFmpeg"}


@app.post("/render")
def render(payload: RenderRequest, authorization: str | None = Header(default=None)):
    if not _authorized(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise HTTPException(status_code=503, detail="Telegram bot token is not configured.")
    project = payload.project
    voice = project.get("voice", {})
    if not voice.get("file_id"):
        raise HTTPException(status_code=422, detail="Project requires a saved narration voice file ID.")
    if payload.aspect not in {"16:9", "9:16", "4:5"}:
        raise HTTPException(status_code=422, detail="Aspect must be 16:9, 9:16 or 4:5.")
    animation_project = payload.animation_project
    generated_backgrounds: dict[str, bytes] = {}
    drive_assets = payload.animation_drive_assets
    production = project.get("production") or {}
    if (production.get("animation_auto_authoring") or {}).get("enabled") is True:
        try:
            prepared = prepare_automatic_owned_animation(
                project,
                worker_url=os.getenv("UNTRACED_WORKER_URL", ""),
                token=os.getenv("RENDER_RUNNER_TOKEN", ""),
                session=requests,
            )
            animation_project = prepared["animation_project"]
            drive_assets = prepared["animation_drive_assets"]
            generated_backgrounds = prepared["generated_backgrounds"]
        except AutomaticSceneAuthoringError as exc:
            raise HTTPException(status_code=422, detail="Automatic owned 2D scene authoring is blocked: " + str(exc)) from exc
    if animation_project is None and production.get("animation_scene_authoring"):
        try:
            animation_project = compile_telegram_production_project(project)
        except TelegramProjectCompileError as exc:
            raise HTTPException(status_code=422, detail=f"Saved Telegram animation authoring is incomplete: {exc}") from exc
    animation_requested = animation_project is not None or payload.animation_assets is not None or payload.animation_drive_assets is not None
    if (drive_assets is None and animation_project is not None
            and animation_project.get("image_less_mode") is not True
            and not payload.animation_assets):
        scene_character_ids = {
            str(sprite.get("character_id"))
            for scene in animation_project.get("scenes", [])
            for sprite in (scene.get("sprites") or [])
            if isinstance(sprite, dict) and sprite.get("character_id")
        }
        if scene_character_ids:
            try:
                drive_assets = build_private_character_asset_map(
                    (project.get("production") or {}).get("character_assets") or {},
                    character_ids=scene_character_ids,
                )
                animation_requested = True
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
    scenes = sorted(project.get("production", {}).get("scenes", []), key=lambda x: int(x.get("scene", 0)))
    if not animation_requested:
        if not payload.allow_legacy_slideshow:
            raise HTTPException(status_code=422, detail="Owned 2D animation manifest is missing. Still-image slideshow fallback is disabled.")
        if not scenes:
            raise HTTPException(status_code=422, detail="Explicit legacy slideshow mode requires scene images and narration.")
        missing = [str(item.get("scene")) for item in scenes if not item.get("image_file_id")]
        if missing:
            raise HTTPException(status_code=422, detail="Missing generated image IDs for scenes: " + ", ".join(missing))
    elif animation_project is None or (
        payload.animation_assets is None and drive_assets is None and animation_project.get("image_less_mode") is not True
    ):
        raise HTTPException(status_code=422, detail="2D animation requires animation_project and either animation_assets or explicit image_less_mode; no slideshow fallback is allowed.")
    try:
        with tempfile.TemporaryDirectory(prefix="untraced-runner-") as tmp:
            root = Path(tmp)
            if animation_requested:
                output = _render_owned_2d(
                    token, animation_project, payload.animation_assets or {},
                    voice["file_id"], root, payload.aspect,
                    drive_assets,
                    str(project.get("project_id") or ""), str(project.get("owner_user_id") or ""),
                    generated_backgrounds,
                    voice_config=voice,
                )
                render_mode = "owned_2d_animation"
                scene_count = len(animation_project["scenes"])
            else:
                image_paths = []
                for index, scene in enumerate(scenes, 1):
                    target = root / f"scene_{index:04d}.jpg"
                    _telegram_file(token, scene["image_file_id"], target)
                    image_paths.append(str(target))
                audio = _telegram_file(token, voice["file_id"], root / "narration.wav")
                output = root / "final.mp4"
                render_slideshow(image_paths, str(audio), str(output), aspect=payload.aspect)
                render_mode = "legacy_slideshow"
                scene_count = len(scenes)
            branded_output = root / "UNTRACED_branded_final.mp4"
            append_brand_end_card(output, branded_output, payload.aspect, root)
            output = branded_output
            technical_qc = run_final_video_qc(output, aspect=payload.aspect)
            result = _send_video(token, payload.chat_id, output, project, payload.callback_ref, payload.aspect)
            return {
                "ok": True,
                "project_id": project.get("project_id"),
                "scene_count": scene_count,
                "render_mode": render_mode,
                "video_file_id": result.get("video", {}).get("file_id"),
                "telegram_message_id": result.get("message_id"),
                "status": "awaiting_final_video_approval",
                "technical_qc": technical_qc,
            }
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Telegram media transfer failed: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Render failed: {exc}") from exc
