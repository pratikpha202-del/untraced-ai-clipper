"""GitHub Actions entry point for free, ephemeral UNTRACED rendering."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from app import _send_video, _send_drive_link, _telegram_file, _render_owned_2d
from brand_end_card import append_brand_end_card
import requests
from services.video_renderer import render_slideshow
from render_mode import is_documentary_mode, resolve_render_mode
from final_video_qc import run_final_video_qc
from animation_assets import build_private_character_asset_map
from animation_checkpoint_client import persist_animation_checkpoint
from automatic_scene_authoring import (
    AutomaticSceneAuthoringError, prepare_automatic_owned_animation,
)
from untraced_2d_engine.engine import _ffmpeg_subprocess_env
from untraced_2d_engine.procedural_audio import generate_procedural_bgm
from dialogue_tts import build_dialogue_plan, render_dialogue_track, mix_narration_and_dialogue
from untraced_2d_engine.telegram_project_compiler import (
    TelegramProjectCompileError, compile_telegram_production_project,
)



def _upload_private_drive_asset(video: Path, project_id: str, user_id: str, aspect: str) -> dict:
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not worker_url or not token:
        raise RuntimeError("Private Google Drive upload is not configured for this render runner.")
    with video.open("rb") as stream:
        response = requests.post(
            worker_url + "/render-assets",
            headers={"Authorization": "Bearer " + token},
            data={"project_id": project_id, "user_id": user_id, "aspect": aspect},
            files={"video": (video.name, stream, "video/mp4")},
            timeout=(30, 900),
        )
    try:
        body = response.json()
    except Exception as exc:
        raise RuntimeError("UNTRACED Worker returned a non-JSON Drive upload response.") from exc
    if not response.ok or not body.get("ok") or not body.get("drive_file_id"):
        raise RuntimeError("Private Google Drive upload failed: " + str(body.get("error") or response.status_code))
    return body


def _download_private_drive_scene_image(project_id: str, user_id: str, scene_number: int, drive_file_id: str, target: Path) -> None:
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not worker_url or not token:
        raise RuntimeError("Private Drive scene-image download is not configured.")
    response = requests.get(
        worker_url + "/render-scene-image",
        headers={"Authorization": "Bearer " + token},
        params={"project_id": project_id, "user_id": user_id, "scene": scene_number, "file_id": drive_file_id},
        timeout=(30, 180),
    )
    if not response.ok or not response.content:
        try:
            detail = response.json().get("error", response.status_code)
        except Exception:
            detail = response.status_code
        raise RuntimeError("Private Drive scene image download failed for scene " + str(scene_number) + ": " + str(detail))
    target.write_bytes(response.content)


def _download_private_drive_dialogue_audio(project_id: str, user_id: str, target: Path) -> Path:
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not worker_url or not token:
        raise RuntimeError("Private Drive dialogue audio download is not configured.")
    response = requests.get(
        worker_url + "/render-dialogue-audio",
        headers={
            "Authorization": "Bearer " + token,
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
            "sec-ch-ua": '"Chromium";v="131", "Google Chrome";v="131", "Not_A Brand";v="24"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Linux"',
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
        },
        params={"project_id": project_id, "user_id": user_id},
        timeout=(30, 300),
    )
    if not response.ok or not response.content:
        try:
            detail = response.json().get("error", response.status_code)
        except Exception:
            detail = response.status_code
        raise RuntimeError("Private Drive dialogue audio download failed: " + str(detail))
    expected = response.headers.get("x-content-sha256", "")
    if expected:
        import hashlib
        actual = hashlib.sha256(response.content).hexdigest()
        if actual != expected:
            raise RuntimeError("Saved private Drive dialogue audio failed SHA-256 verification.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.content)
    return target



def _download_private_drive_voice_reference(project_id: str, user_id: str, target: Path) -> Path:
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not worker_url or not token:
        raise RuntimeError("Private Drive voice-reference download is not configured.")
    response = requests.get(
        worker_url + "/render-voice-reference",
        headers={"Authorization": "Bearer " + token},
        params={"project_id": project_id, "user_id": user_id},
        timeout=(30, 180),
    )
    if not response.ok or not response.content:
        try:
            detail = response.json().get("error", response.status_code)
        except Exception:
            detail = response.status_code
        raise RuntimeError("Private Drive personal voice reference could not be loaded: " + str(detail))
    expected = response.headers.get("x-content-sha256", "")
    if expected:
        import hashlib
        actual = hashlib.sha256(response.content).hexdigest()
        if actual != expected:
            raise RuntimeError("Private Drive personal voice reference failed SHA-256 verification.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.content)
    if target.stat().st_size <= 44:
        raise RuntimeError("Private Drive personal voice reference is empty.")
    return target


def _upload_private_drive_dialogue_audio(
    audio: Path, project_id: str, user_id: str, turns: int, duration_seconds: float
) -> dict:
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not worker_url or not token:
        raise RuntimeError("Private Drive dialogue audio upload is not configured.")
    with audio.open("rb") as stream:
        response = requests.post(
            worker_url + "/render-dialogue-audio",
            headers={"Authorization": "Bearer " + token},
            data={
                "project_id": project_id, "user_id": user_id,
                "turns": str(turns), "duration_seconds": str(duration_seconds),
            },
            files={"audio": (audio.name, stream, "audio/wav")},
            timeout=(30, 900),
        )
    try:
        body = response.json()
    except Exception as exc:
        raise RuntimeError("UNTRACED Worker returned a non-JSON dialogue checkpoint response.") from exc
    if not response.ok or not body.get("ok") or not body.get("drive_file_id"):
        raise RuntimeError("Private Drive dialogue audio checkpoint failed: " + str(body.get("error") or response.status_code))
    return body


def _probe_audio_duration_seconds(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env(),
    )
    duration = float(result.stdout.strip())
    if duration <= 0:
        raise RuntimeError("Rendered audio has no positive duration.")
    return duration


def _prepare_narration_with_character_dialogue(
    project: dict, voice: dict, narration: Path, root: Path, user_id: str
) -> Path:
    scenes = (project.get("production") or {}).get("scenes") or []
    has_dialogue = any(
        isinstance(line, dict) and str(line.get("text") or "").strip()
        for scene in scenes for line in (scene.get("dialogues") or [])
    )
    if not has_dialogue:
        return narration
    project_id = str(project.get("project_id") or "")
    checkpoint = voice.get("character_dialogue") or {}
    dialogue_path = root / "character_dialogue.wav"
    if checkpoint.get("drive_file_id") and checkpoint.get("provider") == "Mithi v1 Edge":
        _download_private_drive_dialogue_audio(project_id, user_id, dialogue_path)
        plan = build_dialogue_plan(project, narration_duration_seconds=_probe_audio_duration_seconds(narration))
        voice["dialogue_timeline"] = [
            {**segment, "mute_end_seconds": segment.get("scene_end_seconds", segment["end_seconds"])}
            for segment in (plan.get("dialogue") or [])
        ]
        print("Reused saved Mithi dialogue audio checkpoint from private Drive.", flush=True)
    else:
        model_dir = Path(os.environ.get("MITHI_EDGE_MODEL_DIR", "models/mithi-v1-edge"))
        result = render_dialogue_track(
            project, model_dir=model_dir, output_file=dialogue_path,
            threads=max(1, min(4, int(os.environ.get("MITHI_EDGE_THREADS", "2")))),
            narration_file=narration,
        )
        if not result:
            return narration
        voice["dialogue_timeline"] = result.get("segments") or []
        voice["dialogue_duration_seconds"] = float(result["duration_seconds"])
        saved = _upload_private_drive_dialogue_audio(
            dialogue_path, project_id, user_id,
            int(result["line_count"]), float(result["duration_seconds"])
        )
        print(
            "Mithi Edge dialogue generated and checkpointed to private Drive: "
            + str(saved.get("drive_file_id")) + " (" + str(result["line_count"]) + " lines).",
            flush=True,
        )
    mixed = root / "narration_with_dialogue.wav"
    return mix_narration_and_dialogue(
        narration, dialogue_path, mixed,
        dialogue_timeline=voice.get("dialogue_timeline") or [],
    )


def _notify_master_render_event(
    event: str, project_id: str, user_id: str, error: str = "",
    *, stage: str = "", stage_status: str = "", aspect: str = "all",
    progress: dict | None = None,
) -> None:
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not worker_url or not token or not project_id or not user_id:
        print("Master Agent render callback skipped: Worker URL, token or project identity missing.", flush=True)
        return
    if os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        print("Master Agent callback is reserved for event-driven workflow_dispatch renders.", flush=True)
        return
    event_id = os.environ.get("GITHUB_RUN_ID") or str(int(__import__("time").time()))
    if event == "stage":
        stage_code = {
            "animation_authoring": "author", "animation_render": "anim",
            "compositing": "comp", "mastering": "master", "final_qc": "qc",
        }.get(stage, "stage")
        status_code = {"running": "run", "completed": "ok", "failed": "fail"}.get(stage_status, "state")
        aspect_code = {"9:16": "916", "16:9": "169", "4:5": "45", "all": "all"}.get(aspect, "all")
        event_id += "-s-" + stage_code + "-" + status_code + "-" + aspect_code
    elif event == "heartbeat":
        aspect_code = {"9:16": "916", "16:9": "169", "4:5": "45"}.get(aspect, "all")
        event_id += "-p-" + aspect_code + "-" + str((progress or {}).get("completed_frames") or "0")
    try:
        response = requests.post(
            worker_url + "/internal/render-event",
            headers={"Authorization": "Bearer " + token},
            json={
                "project_id": project_id, "user_id": user_id, "event": event,
                "event_id": event_id, "error": error[:500],
                "stage": stage, "stage_status": stage_status, "aspect": aspect,
                "run_id": os.environ.get("GITHUB_RUN_ID", event_id)[:80],
                "progress": progress if event == "heartbeat" else None,
            },
            timeout=(5, 10) if event == "heartbeat" else (15, 30),
        )
        if not response.ok:
            print("Master Agent render callback failed: HTTP " + str(response.status_code), flush=True)
        else:
            print("Master Agent received render " + event + " event.", flush=True)
    except Exception as exc:
        # A notification failure must not invalidate a successfully rendered MP4.
        print("Master Agent render callback unavailable: " + str(exc)[:250], flush=True)


def _fit_telegram_preview_size(video: Path, max_size_mb: float = 49.0) -> float:
    """Keep the native 1080p preview below Telegram's upload cap without dropping resolution."""
    size_mb = video.stat().st_size / (1024 * 1024)
    if size_mb <= max_size_mb:
        return size_mb
    for crf in (28, 29, 30):
        candidate = video.with_name(f"{video.stem}_telegram_crf{crf}{video.suffix}")
        print(
            f"Telegram preview is {size_mb:.1f} MB; preserving {video.name} resolution "
            f"and retrying delivery encode at CRF {crf}.",
            flush=True,
        )
        subprocess.run([
            "ffmpeg", "-hide_banner", "-y", "-i", str(video),
            "-map", "0:v:0", "-map", "0:a:0",
            "-c:v", "libx264", "-preset", "slow", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-c:a", "copy",
            "-movflags", "+faststart", str(candidate),
        ], check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
        candidate_size_mb = candidate.stat().st_size / (1024 * 1024)
        if candidate_size_mb <= max_size_mb:
            os.replace(candidate, video)
            print(
                f"Telegram delivery encode passed size budget: {candidate_size_mb:.1f} MB "
                f"at native {video.name} dimensions.",
                flush=True,
            )
            return candidate_size_mb
        candidate.unlink(missing_ok=True)
        size_mb = candidate_size_mb
    raise RuntimeError(
        f"{video.name} remains above Telegram's {max_size_mb:.0f} MB delivery budget "
        f"after safe 1080p compression attempts ({size_mb:.1f} MB)."
    )


def main() -> dict:
    raw = os.environ.get("UNTRACED_RENDER_PAYLOAD", "")
    if not raw:
        payload_file = os.environ.get("UNTRACED_RENDER_PAYLOAD_FILE", "")
        if payload_file:
            raw = Path(payload_file).read_text(encoding="utf-8")
    if not raw:
        raise SystemExit("UNTRACED_RENDER_PAYLOAD or UNTRACED_RENDER_PAYLOAD_FILE is required.")
    payload = json.loads(raw)
    project = payload.get("project") or {}
    chat_id = int(payload.get("chat_id") or 0)
    callback_ref = str(payload.get("callback_ref") or "")
    repair_only = payload.get("repair_only") is True
    user_id = str(project.get("owner_user_id") or payload.get("user_id") or "")
    aspects = payload.get("aspects") or [payload.get("aspect") or "16:9"]
    supported_aspects = ("9:16", "16:9", "4:5")
    aspects = list(dict.fromkeys(str(value) for value in aspects))
    if not aspects or any(value not in supported_aspects for value in aspects):
        raise SystemExit("Aspects must be selected from 9:16, 16:9 and 4:5.")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token or not chat_id or (not repair_only and len(callback_ref) < 8):
        raise SystemExit("Telegram token and chat_id are required; normal preview rendering also requires callback_ref.")

    production = project.get("production") or {}
    documentary_mode = is_documentary_mode(production)
    scenes = sorted(production.get("scenes", []), key=lambda item: int(item.get("scene", 0)))
    voice = project.get("voice") or {}
    animation_project = production.get("animation_project")
    animation_assets = production.get("animation_assets")
    animation_drive_assets = production.get("animation_drive_assets")
    generated_backgrounds: dict[str, bytes] = {}
    if (not documentary_mode and (
            (production.get("animation_auto_authoring") or {}).get("enabled") is True
            or animation_project is not None or production.get("animation_scene_authoring"))):
        _notify_master_render_event(
            "stage", str(project.get("project_id") or ""), user_id,
            stage="animation_authoring", stage_status="running", aspect="all"
        )
    if (not documentary_mode and (production.get("animation_auto_authoring") or {}).get("enabled") is True):
        try:
            prepared = prepare_automatic_owned_animation(
                project,
                worker_url=os.environ.get("UNTRACED_WORKER_URL", ""),
                token=os.environ.get("RENDER_RUNNER_TOKEN", ""),
                session=requests,
            )
            animation_project = prepared["animation_project"]
            animation_drive_assets = prepared["animation_drive_assets"]
            generated_backgrounds = prepared["generated_backgrounds"]
            production["animation_project"] = animation_project
            production["animation_drive_assets"] = animation_drive_assets
            print(
                "Automatic scene authoring complete: "
                + str(prepared["scene_count"]) + " scenes, "
                + str(prepared["character_count"]) + " locked characters, "
                + str(prepared["background_count"]) + " separate procedural backgrounds.",
                flush=True,
            )
        except AutomaticSceneAuthoringError as exc:
            _notify_master_render_event(
                "stage", str(project.get("project_id") or ""), user_id,
                error=str(exc), stage="animation_authoring", stage_status="failed", aspect="all"
            )
            raise SystemExit("Automatic owned 2D scene authoring is blocked: " + str(exc)) from exc
    if not documentary_mode and animation_project is None and production.get("animation_scene_authoring"):
        try:
            animation_project = compile_telegram_production_project(project)
            production["animation_project"] = animation_project
        except TelegramProjectCompileError as exc:
            _notify_master_render_event(
                "stage", str(project.get("project_id") or ""), user_id,
                error=str(exc), stage="animation_authoring", stage_status="failed", aspect="all"
            )
            raise SystemExit("Saved Telegram animation authoring is incomplete: " + str(exc)) from exc
    if (animation_project and animation_project.get("image_less_mode") is not True
            and not animation_assets and animation_drive_assets is None):
        scene_character_ids = {
            str(sprite.get("character_id"))
            for scene in animation_project.get("scenes", [])
            for sprite in (scene.get("sprites") or [])
            if isinstance(sprite, dict) and sprite.get("character_id")
        }
        if scene_character_ids:
            try:
                animation_drive_assets = build_private_character_asset_map(
                    production.get("character_assets") or {},
                    character_ids=scene_character_ids,
                )
                production["animation_drive_assets"] = animation_drive_assets
            except ValueError as exc:
                raise SystemExit(str(exc)) from exc
    if not documentary_mode:
        persist_animation_checkpoint(project, animation_project, animation_drive_assets)
    if animation_project is not None and not documentary_mode:
        _notify_master_render_event(
            "stage", str(project.get("project_id") or ""), user_id,
            stage="animation_authoring", stage_status="completed", aspect="all"
        )
    if documentary_mode:
        render_mode = "documentary_slideshow"
    else:
        try:
            render_mode = resolve_render_mode(production)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    use_owned_2d = render_mode == "owned_2d_animation"
    if not voice.get("file_id"):
        raise SystemExit("Project is missing generated narration.")
    if not use_owned_2d:
        if not scenes:
            raise SystemExit("Project is missing generated scene images.")
        missing = [str(item.get("scene")) for item in scenes if not (item.get("drive_file_id") or item.get("image_file_id"))]
        if missing:
            raise SystemExit("Missing Telegram image IDs for scenes: " + ", ".join(missing))
    with tempfile.TemporaryDirectory(prefix="untraced-gha-") as directory:
        root = Path(directory)
        image_paths = []
        if not use_owned_2d:
            for index, scene in enumerate(scenes, 1):
                target = root / f"scene_{index:04d}.jpg"
                if scene.get("drive_file_id"):
                    _download_private_drive_scene_image(
                        str(project.get("project_id") or ""), user_id, int(scene.get("scene") or index),
                        str(scene["drive_file_id"]), target
                    )
                else:
                    # Backward compatibility for projects created before private Drive image storage.
                    _telegram_file(token, scene["image_file_id"], target)
                image_paths.append(str(target))
                print(f"Downloaded private scene asset {index}/{len(scenes)}", flush=True)
        else:
            print("Owned 2D animation manifest detected; slideshow renderer disabled for this project.", flush=True)
        audio = _telegram_file(token, voice["file_id"], root / "narration.wav")
        # Narration is already generated by the configured AI TTS provider.
        # Never load or synthesize from a personal voice reference.
        if not documentary_mode:
            audio = _prepare_narration_with_character_dialogue(project, voice, audio, root, user_id)
        else:
            print("Narrator-only documentary mode: character dialogue TTS and lip-sync audio are disabled.", flush=True)
        variants = []
        for aspect in aspects:
            source = root / f"source_{aspect.replace(':', 'x')}.mp4"
            final = root / f"UNTRACED_{aspect.replace(':', 'x')}.mp4"
            if use_owned_2d:
                rendered = _render_owned_2d(
                    token, animation_project, animation_assets,
                    voice["file_id"], root / f"owned_{aspect.replace(':', 'x')}", aspect,
                    animation_drive_assets, str(project.get("project_id") or ""), user_id,
                    generated_backgrounds,
                    voice_config=voice,
                    progress_callback=lambda stage, status, details=None: _notify_master_render_event(
                        "heartbeat" if status == "progress" else "stage",
                        str(project.get("project_id") or ""), user_id,
                        stage=stage, stage_status="" if status == "progress" else status,
                        aspect=aspect, progress=details
                    ),
                    narration_override_path=audio,
                )
                source = rendered
            else:
                if documentary_mode:
                    bgm = root / ("documentary_ambient_" + aspect.replace(":", "x") + ".wav")
                    audio_duration = _probe_audio_duration_seconds(audio)
                    requested_mood = str(production.get("music_mood") or "dark_mystery").strip().lower()
                    mood = requested_mood if requested_mood in {"dark_mystery", "romantic_emotional", "high_energy_scifi"} else "dark_mystery"
                    generate_procedural_bgm(bgm, min(3600.0, audio_duration + 1.5), mood=mood)
                    render_slideshow(
                        image_paths, str(audio), str(source), aspect=aspect,
                        background_music_path=str(bgm),
                    )
                else:
                    render_slideshow(image_paths, str(audio), str(source), aspect=aspect)
            # Keep each Telegram preview below the Bot API's 50 MB cloud limit.
            # Native 1080-class outputs for both independent compositions.
            # CRF keeps the Telegram preview under its 50 MB delivery ceiling.
            width = 1920 if aspect == "16:9" else 1080
            height = 1080 if aspect == "16:9" else (1920 if aspect == "9:16" else 1350)
            scaled = root / f"scaled_{aspect.replace(':', 'x')}.mp4"
            _notify_master_render_event(
                "stage", str(project.get("project_id") or ""), user_id,
                stage="mastering", stage_status="running", aspect=aspect
            )
            try:
                subprocess.run([
                    "ffmpeg", "-hide_banner", "-y", "-i", str(source),
                    # Trim a narrow outer safety margin before aspect-fill. Owned 2D scene frames can carry a few pixels of embedded black canvas at an edge; plain scale/crop preserves that strip and final QC correctly rejects it. The 12% center trim removes thicker edge mattes, then aspect-fill guarantees exact output dimensions without letterboxing.
                    "-vf", f"crop=trunc(iw*0.88/2)*2:trunc(ih*0.88/2)*2,scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps=24,setsar=1",
                    "-c:v", "libx264", "-preset", "superfast", "-crf", "27", "-threads", "0",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(scaled)
                ], check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env())
                # Every deliverable ends with the same UNTRACED brand identity,
                # composed safely for its own aspect ratio.
                append_brand_end_card(scaled, final, aspect, root)
                size_mb = final.stat().st_size / (1024 * 1024)
            except Exception as exc:
                _notify_master_render_event(
                    "stage", str(project.get("project_id") or ""), user_id,
                    error=str(exc), stage="mastering", stage_status="failed", aspect=aspect
                )
                raise
            _notify_master_render_event(
                "stage", str(project.get("project_id") or ""), user_id,
                stage="mastering", stage_status="completed", aspect=aspect
            )
            # Delivery is blocked until an independent technical MP4 integrity check passes.
            _notify_master_render_event(
                "stage", str(project.get("project_id") or ""), user_id,
                stage="final_qc", stage_status="running", aspect=aspect
            )
            try:
                technical_qc = run_final_video_qc(final, aspect=aspect)
            except Exception as exc:
                _notify_master_render_event(
                    "stage", str(project.get("project_id") or ""), user_id,
                    error=str(exc), stage="final_qc", stage_status="failed", aspect=aspect
                )
                raise
            _notify_master_render_event(
                "stage", str(project.get("project_id") or ""), user_id,
                stage="final_qc", stage_status="completed", aspect=aspect
            )
            print("Final MP4 technical QC passed:", json.dumps(technical_qc), flush=True)
            # Preserve the full-quality master. Telegram's upload cap applies only
            # to direct video upload; larger MP4s are delivered through private Drive.
            drive_asset = _upload_private_drive_asset(final, str(project.get("project_id") or ""), user_id, aspect)
            variant = {
                "aspect": aspect,
                "size_mb": round(size_mb, 2),
                "drive_file_id": drive_asset["drive_file_id"],
                "technical_qc": technical_qc,
            }
            # The two user-facing deliverables are independently reviewed:
            # vertical short (9:16) and horizontal YouTube long (16:9).
            # 4:5 remains a private Drive derivative and is not an approval gate.
            if aspect in {"9:16", "16:9"} and not repair_only:
                if size_mb <= 49:
                    try:
                        result = _send_video(token, chat_id, final, project, callback_ref, aspect)
                        video = result.get("video") or {}
                        file_id = str(video.get("file_id") or "")
                        if not file_id:
                            raise RuntimeError(f"Telegram did not return the {aspect} approval video file ID.")
                        variant.update({
                            "telegram_video_file_id": file_id,
                            "telegram_video_file_unique_id": str(video.get("file_unique_id") or ""),
                            "telegram_message_id": result.get("message_id"),
                            "revision": int((project.get("render") or {}).get("revision") or 1),
                            "delivery_method": "telegram_video",
                        })
                    except Exception as telegram_error:
                        # The full-quality MP4 is already safely stored in private Drive.
                        # A Telegram Bot API upload failure must not discard the finished render.
                        drive_link = "https://drive.google.com/file/d/" + str(drive_asset["drive_file_id"]) + "/view"
                        result = _send_drive_link(token, chat_id, drive_link, project, callback_ref, aspect, size_mb)
                        variant.update({
                            "telegram_message_id": result.get("message_id"),
                            "drive_view_url": drive_link,
                            "revision": int((project.get("render") or {}).get("revision") or 1),
                            "delivery_method": "private_drive_link_fallback",
                            "telegram_upload_error": str(telegram_error)[:300],
                        })
                else:
                    drive_link = "https://drive.google.com/file/d/" + str(drive_asset["drive_file_id"]) + "/view"
                    result = _send_drive_link(token, chat_id, drive_link, project, callback_ref, aspect, size_mb)
                    variant.update({
                        "telegram_message_id": result.get("message_id"),
                        "drive_view_url": drive_link,
                        "revision": int((project.get("render") or {}).get("revision") or 1),
                        "delivery_method": "private_drive_link",
                    })
            variants.append(variant)
        if repair_only:
            delivery = {
                "repair_only": True,
                "variants": variants,
                "scene_count": len(animation_project["scenes"]) if use_owned_2d else len(scenes),
                "render_mode": render_mode,
            }
        else:
            # A large full-quality MP4 is delivered as a private Drive link,
            # not a Telegram video upload. Keep the legacy top-level file ID only
            # when at least one required preview was uploaded directly to Telegram.
            delivery = {
                "telegram_video_file_id": next(
                    (item.get("telegram_video_file_id") for item in variants
                     if item.get("telegram_video_file_id")),
                    None,
                ),
                "telegram_videos": variants,
                "scene_count": len(animation_project["scenes"]) if use_owned_2d else len(scenes),
                "render_mode": render_mode,
            }
        _notify_master_render_event("completed", str(project.get("project_id") or ""), user_id)
        print(json.dumps({
            "ok": True, "project_id": project.get("project_id"),
            "scene_count": len(animation_project["scenes"]) if use_owned_2d else len(scenes),
            "render_mode": render_mode, "variants": [{"aspect": item["aspect"], "size_mb": item["size_mb"]} for item in variants]
        }), flush=True)
        return delivery


if __name__ == "__main__":
    main()
