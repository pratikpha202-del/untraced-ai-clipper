"""Poll D1 for ready UNTRACED projects and render one MP4 on a free GitHub runner."""
from __future__ import annotations

import json
import hashlib
import os
import subprocess
import sys
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from character_asset_stage import generate_character_assets_for_project
from render_mode import needs_character_asset_stage
from untraced_2d_engine.cloudflare_image_generator import FreeWorkersAIQuotaExceeded


def project_has_character_dialogue(project: dict) -> bool:
    production = project.get("production") or {}
    scenes = production.get("scenes") or []
    return any(
        isinstance(line, dict) and str(line.get("text") or "").strip()
        for scene in scenes if isinstance(scene, dict)
        for line in (scene.get("dialogues") or [])
    )


def _mithi_subprocess_env() -> dict[str, str]:
    """Do not pass the potentially huge serialized project payload to child processes."""
    env = os.environ.copy()
    env.pop("UNTRACED_RENDER_PAYLOAD", None)
    return env


def ensure_mithi_edge_runtime(project: dict) -> bool:
    """Install CPU TTS dependencies and repair the pinned model cache only when needed."""
    if not project_has_character_dialogue(project):
        return False

    import importlib.util

    install_env = _mithi_subprocess_env()
    required_modules = (
        "torch", "transformers", "safetensors", "sentencepiece", "numpy",
        "soundfile", "misaki", "espeakng_loader", "phonemizer", "spacy", "num2words", "huggingface_hub",
    )
    missing = [name for name in required_modules if importlib.util.find_spec(name) is None]
    if missing:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--index-url",
             "https://download.pytorch.org/whl/cpu", "torch>=2.4"],
            check=True, env=install_env,
        )
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r",
             str(ROOT / "render-runner" / "requirements-mithi.txt")],
            check=True, env=install_env,
        )
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "huggingface_hub"],
            check=True, env=install_env,
        )

    import spacy
    if not spacy.util.is_package("en_core_web_sm"):
        subprocess.run(
            [sys.executable, "-m", "spacy", "download", "en_core_web_sm"],
            check=True, env=install_env,
        )

    model_dir = ROOT / "models" / "mithi-v1-edge"
    entrypoint = model_dir / "run.py"
    if not entrypoint.is_file():
        import shutil
        from huggingface_hub import hf_hub_download, snapshot_download

        revision = "7daa03162a35644293950c8db367d9690e9552ee"
        print("Mithi Edge model cache is incomplete; repairing pinned CPU model.", flush=True)
        shutil.rmtree(model_dir, ignore_errors=True)
        model_dir.mkdir(parents=True, exist_ok=True)
        snapshot_download(
            repo_id="Oomni/mithi-v1-edge",
            revision=revision,
            local_dir=str(model_dir),
            allow_patterns=["run.py", "config.json", "*.safetensors", "indic_encoder/*", "LICENSE"],
        )
        if not entrypoint.is_file():
            print("Snapshot omitted run.py; downloading the pinned entrypoint directly.", flush=True)
            hf_hub_download(
                repo_id="Oomni/mithi-v1-edge",
                filename="run.py",
                revision=revision,
                local_dir=str(model_dir),
            )
    if not entrypoint.is_file() or entrypoint.stat().st_size < 1000:
        raise RuntimeError("Pinned Mithi Edge download did not provide a valid models/mithi-v1-edge/run.py")
    print("Mithi Edge CPU runtime and run.py verified.", flush=True)
    return True



ZONOS3_RUNTIME_COMMIT = "77a3bafdeb2eb2b99d1c15d2bf3339b6062bfc74"


def ensure_zonos3_cpu_runtime(project: dict) -> None:
    """Fetch the owner's private voice sample and prepare the pinned native CPU runtime."""
    project_id = str(project.get("project_id") or "")
    user_id = str(project.get("owner_user_id") or "")
    worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
    token = os.environ.get("RENDER_RUNNER_TOKEN", "")
    if not project_id or not user_id or not worker_url or not token:
        raise RuntimeError("ZONOS3 owner voice requires a project owner, Worker URL and private render token.")

    models_root = ROOT / "models"
    models_root.mkdir(parents=True, exist_ok=True)
    reference_audio = models_root / "UNTRACED_voice_reference.wav"
    if not reference_audio.is_file():
        query = urllib.parse.urlencode({"project_id": project_id, "user_id": user_id})
        request = urllib.request.Request(
            worker_url + "/render-voice-reference?" + query,
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "audio/wav",
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
                "sec-ch-ua": '"Chromium";v="131", "Google Chrome";v="131", "Not_A Brand";v="24"',
                "sec-ch-ua-mobile": "?0",
                "sec-ch-ua-platform": '"Linux"',
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Dest": "empty",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                reference_bytes = response.read()
                expected_sha = response.headers.get("x-content-sha256", "")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError("Private Drive owner voice reference could not be downloaded: " + detail[:500]) from exc
        if len(reference_bytes) <= 44 or len(reference_bytes) > 20 * 1024 * 1024:
            raise RuntimeError("Private Drive owner voice reference is empty or exceeds the 20 MB limit.")
        actual_sha = hashlib.sha256(reference_bytes).hexdigest()
        if not expected_sha or actual_sha != expected_sha:
            raise RuntimeError("Private Drive owner voice reference failed SHA-256 verification.")
        reference_audio.write_bytes(reference_bytes)
        print("Private Drive owner voice reference downloaded and SHA-256 verified.", flush=True)

    zonos_root = models_root / "zonos3"
    ggml_root = zonos_root / "servers" / "ggml"
    cli_path = ggml_root / "build" / "zonos3-cli"
    if not cli_path.is_file():
        import shutil

        repository_url = "https://github.com/Zyphra/ZONOS3-Mini.git"
        if not (zonos_root / ".git").is_dir():
            shutil.rmtree(zonos_root, ignore_errors=True)
            subprocess.run(
                ["git", "clone", "--filter=blob:none", "--no-checkout", repository_url, str(zonos_root)],
                check=True, env=_mithi_subprocess_env(),
            )
        subprocess.run(
            ["git", "-C", str(zonos_root), "fetch", "--depth", "1", "origin", ZONOS3_RUNTIME_COMMIT],
            check=True, env=_mithi_subprocess_env(),
        )
        subprocess.run(
            ["git", "-C", str(zonos_root), "checkout", ZONOS3_RUNTIME_COMMIT],
            check=True, env=_mithi_subprocess_env(),
        )
        subprocess.run(
            ["git", "-C", str(zonos_root), "submodule", "update", "--init", "--recursive"],
            check=True, env=_mithi_subprocess_env(),
        )
        cargo_bin = Path.home() / ".cargo" / "bin"
        if not (cargo_bin / "cargo").is_file():
            subprocess.run(
                ["bash", "-lc", "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y"],
                check=True, env=_mithi_subprocess_env(),
            )
        os.environ["PATH"] = str(cargo_bin) + os.pathsep + os.environ.get("PATH", "")
        subprocess.run(
            ["cmake", "-B", "build", "-DCMAKE_BUILD_TYPE=Release"],
            cwd=str(ggml_root), check=True, env=_mithi_subprocess_env(),
        )
        subprocess.run(
            ["cmake", "--build", "build", "-j2", "--target", "zonos3-cli"],
            cwd=str(ggml_root), check=True, env=_mithi_subprocess_env(),
        )
    if not cli_path.is_file() or not os.access(cli_path, os.X_OK):
        raise RuntimeError("Pinned ZONOS3 native CPU CLI could not be built.")

    gguf_dir = ggml_root / "gguf"
    required_weights = [
        gguf_dir / "backbone-ptq.gguf",
        gguf_dir / "zac-keep2.gguf",
        gguf_dir / "spk-encoder.gguf",
    ]
    if not all(path.is_file() and path.stat().st_size > 1_000_000 for path in required_weights):
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "huggingface_hub"],
            check=True, env=_mithi_subprocess_env(),
        )
        subprocess.run(
            [
                "hf", "download", "Zyphra/ZONOS3-Mini",
                "gguf/backbone-ptq.gguf", "gguf/zac-keep2.gguf", "gguf/spk-encoder.gguf",
                "--local-dir", ".",
            ],
            cwd=str(ggml_root), check=True, env=_mithi_subprocess_env(),
        )
    if not all(path.is_file() and path.stat().st_size > 1_000_000 for path in required_weights):
        raise RuntimeError("ZONOS3 CPU GGUF backbone, decoder or speaker encoder is missing.")

    os.environ["UNTRACED_PERSONAL_VOICE_REQUIRED"] = "true"
    os.environ["ZONOS3_ROOT"] = str(zonos_root)
    os.environ["ZONOS3_REFERENCE_AUDIO"] = str(reference_audio)
    os.environ["ZONOS3_CLI_PATH"] = str(cli_path)
    os.environ["ZONOS3_BACKBONE_PATH"] = str(required_weights[0])
    print("Pinned ZONOS3 native CPU runtime, Marathi-capable weights and owner voice are ready.", flush=True)


def request_json(url: str, token: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            # Cloudflare Browser Integrity Check rejects Python-urllib's default UA
            # before the authenticated Worker route can evaluate its bearer token.
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
            "sec-ch-ua": '"Chromium";v="131", "Google Chrome";v="131", "Not_A Brand";v="24"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Linux"',
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"API request failed ({exc.code}): {detail[:600]}") from exc


def d1_query(base: str, database_id: str, token: str, sql: str, params: list | None = None) -> dict:
    body = request_json(
        f"{base}/{database_id}/query",
        token,
        method="POST",
        payload={"sql": sql, "params": params or []},
    )
    if not body.get("success"):
        raise RuntimeError(f"D1 query failed: {body.get('errors', body)}")
    results = body.get("result") or []
    return results[0] if results else {}


def has_owned_rig_assets(production: dict) -> bool:
    """Recognize both Telegram and private-Drive rig asset maps."""
    if not isinstance(production, dict):
        return False
    return any(
        isinstance(production.get(key), dict) and bool(production[key])
        for key in ("animation_assets", "animation_drive_assets")
    )


def is_background_only_qc_eligible(project: dict) -> bool:
    """Allow deferred visual review only for explicit background-only projects."""
    production = project.get("production") or {}
    if production.get("image_generation_mode") != "background_only":
        return False
    images_qc = (project.get("images") or {}).get("qc") or {}
    if images_qc.get("status") not in ("passed", "deferred"):
        return False
    scenes = production.get("scenes") or []
    return bool(scenes) and all(
        isinstance(scene, dict)
        and (scene.get("qc") or {}).get("status") in ("passed", "deferred")
        for scene in scenes
    )


def is_quota_free_background_recovery_eligible(project: dict) -> bool:
    """Route safe background-only projects around exhausted image-provider quotas."""
    if not isinstance(project, dict) or project.get("status") not in ("images_generating", "images_ready", "awaiting_video_approval"):
        return False
    images = project.get("images") or {}
    production = project.get("production") or {}
    script = project.get("script") or {}
    voice = project.get("voice") or {}
    render = project.get("render") or {}
    if not all(isinstance(value, dict) for value in (images, production, script, voice, render)):
        return False
    authoring = production.get("animation_auto_authoring") or {}
    bible = production.get("character_bible") or {}
    scenes = production.get("scenes") or []
    generation = production.get("character_asset_generation") or {}
    image_quota_paused = str(images.get("status") or "").lower() == "paused_daily_neuron_limit"
    character_quota_paused = str(generation.get("status") or "").lower() == "paused_daily_neuron_limit"
    if not (image_quota_paused or character_quota_paused):
        return False
    if not isinstance(scenes, list) or not scenes:
        return False
    # For a character-rig quota pause, only bypass image generation when every
    # approved scene checkpoint is already safely stored and visually reviewed
    # or explicitly deferred. Preserve the older scene-image quota recovery path.
    if character_quota_paused and not (
        all(
            isinstance(scene, dict)
            and bool(scene.get("drive_file_id"))
            and str((scene.get("qc") or {}).get("status") or "").lower() in ("passed", "deferred")
            for scene in scenes
        )
        and str(((images.get("qc") or {}).get("status") or "")).lower() in ("passed", "deferred")
    ):
        return False
    render_status = str(render.get("status") or "").lower()
    render_is_retryable = render_status in ("", "failed", "queued") or (
        project.get("status") == "awaiting_video_approval" and render_status == "rendering"
    )
    return (
        production.get("image_generation_mode") == "background_only"
        and isinstance(authoring, dict)
        and authoring.get("enabled", True) is not False
        and isinstance(bible, dict)
        and isinstance(bible.get("characters"), list)
        and bool(bible["characters"])
        and script.get("status") == "approved"
        and bool(voice.get("file_id"))
        and render_is_retryable
    )

def can_auto_author_owned_animation(production: dict) -> bool:
    """Allow the render runner to build the manifest from approved source checkpoints."""
    if not isinstance(production, dict):
        return False
    config = production.get("animation_auto_authoring") or {}
    procedural_mode = str(production.get("render_engine_mode") or "").strip().lower() == "quota_free_procedural"
    background_only_mode = production.get("image_generation_mode") == "background_only"
    if not isinstance(config, dict) or (
        config.get("enabled") is not True
        and not (procedural_mode and "enabled" not in config)
        and not (background_only_mode and config.get("enabled") is not False)
    ):
        return False
    if procedural_mode:
        bible = production.get("character_bible")
        return isinstance(bible, dict) and bool(bible.get("characters"))
    bible = production.get("character_bible")
    if (
        production.get("image_generation_mode") == "background_only"
        and isinstance(bible, dict)
        and isinstance(bible.get("characters"), list)
        and not bible.get("characters")
    ):
        scenes = production.get("scenes")
        return (
            isinstance(scenes, list) and bool(scenes)
            and all(
                isinstance(scene, dict)
                and scene.get("image_role") == "background_only"
                and bool(scene.get("drive_file_id"))
                and (scene.get("qc") or {}).get("status") in {"passed", "deferred"}
                for scene in scenes
            )
        )
    generation = production.get("character_asset_generation") or {}
    return (
        isinstance(generation, dict)
        and str(generation.get("status") or "").lower() == "ready"
        and isinstance(production.get("character_assets"), dict)
        and bool(production["character_assets"])
        and isinstance(production.get("character_bible"), dict)
        and bool((production.get("character_bible") or {}).get("characters"))
    )


def required_render_aspects(project: dict | None) -> list[str]:
    """Return project-pinned approval formats; preserve paired outputs for legacy projects."""
    profile = (project or {}).get("output_profile") or {}
    configured = profile.get("required_aspects")
    if isinstance(configured, list):
        selected = list(dict.fromkeys(str(value) for value in configured if str(value) in {"9:16", "16:9", "4:5"}))
        if selected:
            return selected
    return ["9:16", "16:9"]


def render_aspects_for_project(project: dict | None) -> list[str]:
    """Return formats to render; legacy projects retain their private 4:5 archive variant."""
    required = required_render_aspects(project)
    profile = (project or {}).get("output_profile") or {}
    if not profile.get("required_aspects"):
        return list(dict.fromkeys(required + ["4:5"]))
    return required


def has_missing_required_render_variant(
    variants: dict | None, required_aspects: list[str] | None = None
) -> bool:
    """A stale approval render is incomplete when a project-required aspect is missing."""
    if not isinstance(variants, dict):
        return True
    required = required_aspects or ["9:16", "16:9"]
    return any(
        not isinstance(variants.get(aspect), dict)
        or not str((variants.get(aspect) or {}).get("drive_file_id") or "").strip()
        for aspect in required
    )


def pending_render_variants(
    existing_variants: dict | None, required_aspects: list[str] | None = None
) -> dict[str, dict]:
    """Mark this project's outputs pending while retaining saved Drive checkpoints."""
    existing = existing_variants if isinstance(existing_variants, dict) else {}
    required = required_aspects or ["9:16", "16:9"]
    aspects = list(dict.fromkeys(required + (["4:5"] if required == ["9:16", "16:9"] else [])))
    return {
        aspect: {
            **(existing.get(aspect) if isinstance(existing.get(aspect), dict) else {}),
            "status": "pending",
        }
        for aspect in aspects
    }


def is_render_queue_status_eligible(
    status: str, render_status: str, stale_render: bool = False,
    variants: dict | None = None, required_aspects: list[str] | None = None,
) -> bool:
    """Reclaim queued work or stale renders missing a project-required variant."""
    return (status == "images_ready" and render_status in ("", "queued", "failed")) or (
        status == "images_ready" and render_status == "blocked" and stale_render
    ) or status == "video_rejected" or (
        status == "awaiting_video_approval" and (
            render_status == "queued"
            or (render_status == "rendering" and stale_render and has_missing_required_render_variant(variants, required_aspects))
        )
    )


def validate_telegram_preview_delivery(
    previews: list[dict] | None, required_aspects: list[str] | None = None
) -> None:
    """Require one review preview for every project-required aspect."""
    required = required_aspects or ["9:16"]
    allowed = set(required if required_aspects is not None else ["9:16", "16:9"])
    if not isinstance(previews, list) or not previews:
        raise RuntimeError("Render runner did not deliver the required approval preview(s).")
    aspects = [str(item.get("aspect") or "") for item in previews if isinstance(item, dict)]
    if len(aspects) != len(previews):
        raise RuntimeError("Render runner returned an invalid Telegram preview entry.")
    if len(aspects) != len(set(aspects)):
        raise RuntimeError("Render runner returned duplicate Telegram preview formats.")
    for aspect in required:
        if aspects.count(aspect) != 1:
            raise RuntimeError("Render runner must deliver exactly one " + aspect + " preview.")
    if any(aspect not in {"9:16", "16:9"} for aspect in aspects):
        raise RuntimeError("Render runner returned an unsupported Telegram preview format.")
    if any(aspect not in allowed for aspect in aspects):
        raise RuntimeError("Render runner returned a preview outside the project output profile.")
    for item in previews:
        if item.get("delivery_method") == "private_drive_link":
            drive_url = str(item.get("drive_view_url") or "")
            if not drive_url.startswith("https://drive.google.com/file/d/") or not item.get("telegram_message_id"):
                raise RuntimeError("Private Drive approval preview is missing its link or Telegram review message.")
        elif not item.get("telegram_video_file_id"):
            raise RuntimeError("Telegram video approval preview is missing its uploaded video file ID.")


def build_render_payload_project(project: dict) -> dict:
    """Preserve every approved source checkpoint required by automatic 2D authoring.

    In particular, keep the Character Bible, canonical rig descriptors, authoring
    switch, scene prompts/timing/image roles and animation scene plan. The renderer
    compiles these into its manifest; the queue must not strip them to image IDs.
    """
    if not isinstance(project, dict):
        raise ValueError("Render queue project must be an object.")
    production = project.get("production") or {}
    if not isinstance(production, dict):
        raise ValueError("Render queue production data must be an object.")
    scenes = production.get("scenes") or []
    if not isinstance(scenes, list):
        raise ValueError("Production scenes must be a list.")
    # Preserve the full production contract. This is a private runner hand-off,
    # not a user-facing export; keeping the source objects avoids losing fields
    # needed to author scenes and restore the owner's approved rig assets.
    production_payload = dict(production)
    production_payload["scenes"] = [dict(scene) for scene in scenes if isinstance(scene, dict)]
    # Older background-only projects may have queued automatic authoring before
    # the explicit render mode was persisted. Recover them safely from the
    # existing Character Bible without generating or overwriting scene images.
    bible = production_payload.get("character_bible") or {}
    auto_authoring = production_payload.get("animation_auto_authoring") or {}
    if (
        production_payload.get("image_generation_mode") == "background_only"
        and isinstance(auto_authoring, dict)
        and auto_authoring.get("enabled", True) is not False
        and isinstance(bible, dict)
        and isinstance(bible.get("characters"), list)
        and not bible.get("characters")
        and all(
            isinstance(scene, dict)
            and scene.get("image_role") == "background_only"
            and bool(scene.get("drive_file_id"))
            and (scene.get("qc") or {}).get("status") in {"passed", "deferred"}
            for scene in production_payload["scenes"]
        )
    ):
        # A true background-only project has no character rigs by design.
        # Normalize a missing/null legacy authoring flag only in the private
        # render hand-off; do not mutate the saved approval checkpoint.
        production_payload["animation_auto_authoring"] = {**auto_authoring, "enabled": True}
    elif (
        production_payload.get("image_generation_mode") == "background_only"
        and isinstance(auto_authoring, dict)
        and auto_authoring.get("enabled", True) is not False
        and isinstance(bible, dict)
        and bool(bible.get("characters"))
        and not has_owned_rig_assets(production_payload)
    ):
        production_payload["render_engine_mode"] = "quota_free_procedural"
        # Legacy projects may persist the authoring key with a null value.
        # Normalize only the private render hand-off; never change the stored project.
        production_payload["animation_auto_authoring"] = {**auto_authoring, "enabled": True}
    voice = project.get("voice") or {}
    script = project.get("script") or {}
    # Dialogue TTS needs the approved script language. The queue hand-off must
    # retain this metadata; omitting it makes the renderer receive an empty code.
    script_payload = {"language": script.get("language")} if isinstance(script, dict) else {}
    return {
        "project_id": project.get("project_id"),
        "script": script_payload,
        "owner_user_id": project.get("owner_user_id"),
        "script_version": project.get("script_version") or hashlib.sha256(
            str((project.get("files") or {}).get("scripts/narration.txt")
                or (project.get("script") or {}).get("script")
                or (project.get("script") or {}).get("content") or "").encode("utf-8")
        ).hexdigest(),
        "topic": project.get("topic"),
        "title": project.get("title"),
        "story_title": project.get("story_title"),
        "voice": {"file_id": voice.get("file_id")},
        "narration_text": str((project.get("files") or {}).get("scripts/narration.txt") or ""),
        "production": production_payload,
    }


def main() -> None:
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    cf_token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    telegram_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not account_id or not cf_token or not telegram_token:
        raise SystemExit("CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN and TELEGRAM_BOT_TOKEN are required.")

    base = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/d1/database"
    listing = request_json(f"{base}?name=untraced-telegram-projects&per_page=100", cf_token)
    if not listing.get("success"):
        raise RuntimeError(f"Could not list D1 databases: {listing.get('errors', listing)}")
    database = next((item for item in listing.get("result", []) if item.get("name") == "untraced-telegram-projects"), None)
    if not database or not database.get("uuid"):
        raise RuntimeError("UNTRACED D1 database was not found.")
    database_id = database["uuid"]

    # Projects approved before this auto-publish feature may already have private Drive
    # assets. Queue those uploads separately instead of waiting for a Drive repair.
    auto_publish_pending = d1_query(
        base, database_id, cf_token,
        """SELECT p.project_id, p.user_id
           FROM projects p
           WHERE p.status = 'metadata_approved'
             AND json_extract(p.project_json, '$.metadata.status') = 'approved'
             AND json_extract(p.project_json, '$.render.approval_scope') IN ('entire_package','single_video_output','multiple_video_outputs')
             AND json_extract(p.project_json, '$.render.status') = 'approved'
             AND COALESCE(json_extract(p.project_json, '$.render.auto_publish_queued_at'), '') = ''
             AND (
               COALESCE(json_extract(p.project_json, '$.render.auto_publish_retry_after'), '') = ''
               OR julianday(json_extract(p.project_json, '$.render.auto_publish_retry_after')) <= julianday('now')
             )
             AND (
               (COALESCE(json_extract(p.project_json, '$.content_mode'), '') <> 'story_long_form'
                 AND COALESCE(json_extract(p.project_json, '$.output_profile.kind'), '') <> 'youtube_long_video'
                 AND json_extract(p.project_json, '$.metadata.platforms.youtube_shorts.status') = 'approved'
                 AND COALESCE(json_extract(p.project_json, '$.render.variants."9:16".drive_file_id'), '') <> '')
               OR
               (json_extract(p.project_json, '$.metadata.platforms.youtube_long.status') = 'approved'
                 AND COALESCE(json_extract(p.project_json, '$.render.variants."16:9".drive_file_id'), '') <> '')
             )
             AND EXISTS (SELECT 1 FROM youtube_publish_tokens yt WHERE yt.user_id = p.user_id)
             AND EXISTS (SELECT 1 FROM google_drive_tokens gd WHERE gd.user_id = p.user_id)
           ORDER BY p.updated_at ASC LIMIT 1""",
    )
    auto_rows = auto_publish_pending.get("results") or []
    if auto_rows:
        auto_row = auto_rows[0]
        worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
        render_token = os.environ.get("RENDER_RUNNER_TOKEN", "")
        try:
            if not worker_url or not render_token:
                raise RuntimeError("Automatic YouTube publishing queue is not configured.")
            auto_publish = request_json(
                worker_url + "/internal/auto-publish", render_token, method="POST",
                payload={"project_id": auto_row["project_id"], "user_id": str(auto_row["user_id"])},
            )
            if not auto_publish.get("ok") or not auto_publish.get("queued"):
                raise RuntimeError("Automatic YouTube publishing was not queued: " + str(auto_publish))
        except Exception as exc:
            # Publishing is a separate delivery stage: never fail rendering or
            # stop the global poller because one project's upload could not queue.
            retry_at = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
            error_at = datetime.now(timezone.utc).isoformat()
            detail = (str(exc) or exc.__class__.__name__)[:1000]
            d1_query(
                base, database_id, cf_token,
                """UPDATE projects
                   SET updated_at = ?,
                       project_json = json_set(
                           project_json,
                           '$.render.auto_publish_last_error', ?,
                           '$.render.auto_publish_last_attempt_at', ?,
                           '$.render.auto_publish_retry_after', ?,
                           '$.updated_at', ?
                       )
                   WHERE project_id = ? AND status = 'metadata_approved'
                     AND COALESCE(json_extract(project_json, '$.render.auto_publish_queued_at'), '') = ''""",
                [error_at, detail, error_at, retry_at, error_at, auto_row["project_id"]],
            )
            print(f"YouTube publishing queue deferred for {auto_row['project_id']}; retry after {retry_at}: {detail}", flush=True)
            # Continue the main poll cycle so other projects/jobs are not blocked.
        else:
            queued_at = datetime.now(timezone.utc).isoformat()
            marked = d1_query(
                base, database_id, cf_token,
                """UPDATE projects
                   SET updated_at = ?,
                       project_json = json_set(
                           project_json,
                           '$.render.auto_publish_queued_at', ?,
                           '$.render.auto_publish_queue_source', 'scheduled D1 queue',
                           '$.render.auto_publish_last_error', '',
                           '$.render.auto_publish_retry_after', '',
                           '$.updated_at', ?
                       )
                   WHERE project_id = ? AND status = 'metadata_approved'
                     AND COALESCE(json_extract(project_json, '$.render.auto_publish_queued_at'), '') = ''
                   RETURNING project_id""",
                [queued_at, queued_at, queued_at, auto_row["project_id"]],
            )
            if not marked.get("results"):
                print(f"Automatic YouTube publishing was already marked queued for {auto_row['project_id']}.")
            else:
                print(f"Automatic YouTube publishing queued for {auto_row['project_id']}.", flush=True)
            return
        queued_at = datetime.now(timezone.utc).isoformat()
        marked = d1_query(
            base, database_id, cf_token,
            """UPDATE projects
               SET updated_at = ?,
                   project_json = json_set(
                       project_json,
                       '$.render.auto_publish_queued_at', ?,
                       '$.render.auto_publish_queue_source', 'scheduled D1 queue',
                       '$.updated_at', ?
                   )
               WHERE project_id = ? AND status = 'metadata_approved'
                 AND COALESCE(json_extract(project_json, '$.render.auto_publish_queued_at'), '') = ''
               RETURNING project_id""",
            [queued_at, queued_at, queued_at, auto_row["project_id"]],
        )
        if not marked.get("results"):
            print(f"Automatic YouTube publishing was already marked queued for {auto_row['project_id']}.")
        else:
            print(f"Automatic YouTube Shorts + Long publishing queued for {auto_row['project_id']}.")
        return

    # Reconcile a completed failed render whose callback could not release its
    # event-driven Studio lease. The project failure checkpoint is authoritative:
    # the runner has ended, so this lease must not block the saved-asset retry.
    stale_failed_jobs = d1_query(
        base, database_id, cf_token,
        """SELECT j.job_id, j.project_id
           FROM studio_jobs j
           JOIN projects p ON p.project_id = j.project_id
           WHERE j.stage IN ('story_render', 'reel_creator_render')
             AND j.status IN ('running', 'cancel_requested')
             AND p.status = 'images_ready'
             AND json_extract(p.project_json, '$.render.status') = 'failed'
             AND datetime(p.updated_at) <= datetime('now', '-2 minutes')
           LIMIT 20"""
    )
    for failed_job in stale_failed_jobs.get("results") or []:
        failed_at = datetime.now(timezone.utc).isoformat()
        error_message = "Render attempt ended in failed state; lease released for automatic saved-asset retry."
        d1_query(
            base, database_id, cf_token,
            """UPDATE studio_jobs
               SET status = 'failed', error_code = 'render_failed',
                   error_message = ?, lease_expires_at = NULL, updated_at = ?
               WHERE job_id = ? AND project_id = ?
                 AND status IN ('running', 'cancel_requested')""",
            [error_message, failed_at, failed_job["job_id"], failed_job["project_id"]],
        )
        d1_query(
            base, database_id, cf_token,
            """UPDATE studio_projects
               SET current_job_id = NULL, last_error = ?, updated_at = ?
               WHERE project_id = ? AND current_job_id = ?""",
            [error_message, failed_at, failed_job["project_id"], failed_job["job_id"]],
        )
        print(f"Released expired render lease {failed_job['job_id']} for retry.", flush=True)

    try:
        pending = d1_query(
            base,
            database_id,
            cf_token,
            """SELECT p.project_id, p.user_id, p.project_json,
                      (SELECT c.ref FROM callback_refs c WHERE c.project_id = p.project_id
                       ORDER BY c.created_at DESC LIMIT 1) AS callback_ref
               FROM projects p
               WHERE (
                      p.status = 'images_ready'
                      OR (
                          p.status IN ('images_generating', 'images_ready', 'awaiting_video_approval')
                          AND json_extract(p.project_json, '$.images.status') = 'paused_daily_neuron_limit'
                          AND json_extract(p.project_json, '$.production.image_generation_mode') = 'background_only'
                          AND COALESCE(json_extract(p.project_json, '$.production.animation_auto_authoring.enabled'), 1) = 1
                          AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.character_bible.characters')), 0) > 0
                          AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                          AND (
                              COALESCE(json_extract(p.project_json, '$.render.status'), '') IN ('', 'failed')
                              OR (
                                  p.status = 'awaiting_video_approval'
                                  AND json_extract(p.project_json, '$.render.status') = 'rendering'
                                  AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                                  AND (
                                      EXISTS (
                                      SELECT 1 FROM json_each(COALESCE(
                                        json_extract(p.project_json, '$.output_profile.required_aspects'),
                                        '["9:16","16:9"]'
                                      )) AS required_aspect
                                      WHERE COALESCE(json_extract(
                                        p.project_json,
                                        '$.render.variants."' || required_aspect.value || '".drive_file_id'
                                      ), '') = ''
                                  )
                                  )
                              )
                          )
                      )
                      OR (p.status = 'awaiting_video_approval'
                          AND (
                              json_extract(p.project_json, '$.render.status') = 'queued'
                              OR (
                                  json_extract(p.project_json, '$.render.status') = 'rendering'
                                  AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                                  AND (
                                      EXISTS (
                                      SELECT 1 FROM json_each(COALESCE(
                                        json_extract(p.project_json, '$.output_profile.required_aspects'),
                                        '["9:16","16:9"]'
                                      )) AS required_aspect
                                      WHERE COALESCE(json_extract(
                                        p.project_json,
                                        '$.render.variants."' || required_aspect.value || '".drive_file_id'
                                      ), '') = ''
                                  )
                                  )
                              )
                          ))
                      OR (p.status = 'video_rejected'
                          AND json_extract(p.project_json, '$.render.status') = 'needs_revision')
                      OR (p.status = 'metadata_approved'
                          AND json_extract(p.project_json, '$.metadata.status') = 'approved'
                          AND json_extract(p.project_json, '$.render.approval_scope') IN ('entire_package','single_video_output','multiple_video_outputs')
                          AND COALESCE(json_extract(p.project_json, '$.render.status'), '') NOT IN ('rendering', 'repair_failed')
                          AND (json_extract(p.project_json, '$.render.status') = 'repair_queued' OR EXISTS (SELECT 1 FROM json_each(COALESCE(json_extract(p.project_json, '$.output_profile.required_aspects'), '["9:16","16:9"]')) AS required_aspect WHERE COALESCE(json_extract(p.project_json, '$.render.variants."' || required_aspect.value || '".drive_file_id'), '') = '')))
                 )
                 AND NOT EXISTS (
                      SELECT 1 FROM studio_jobs active_render
                      WHERE active_render.project_id = p.project_id
                        AND active_render.stage IN ('story_render', 'reel_creator_render')
                        AND active_render.status = 'running'
                        AND (active_render.lease_expires_at IS NULL OR julianday(active_render.lease_expires_at) > julianday('now'))
                 )
                 AND (
                      p.status <> 'images_ready'
                      OR COALESCE(json_extract(p.project_json, '$.render.status'), '') <> 'failed'
                      OR COALESCE(json_extract(p.project_json, '$.render.queue_retry_count'), 0) < 3
                 )
                 AND json_extract(p.project_json, '$.script.status') = 'approved'
                 AND json_extract(p.project_json, '$.voice.file_id') IS NOT NULL
                 AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.scenes')), 0) > 0
                 AND (
                      COALESCE(json_extract(p.project_json, '$.images.qc.status'), '') = 'passed'
                      OR (json_extract(p.project_json, '$.production.image_generation_mode') = 'background_only'
                          AND COALESCE(json_extract(p.project_json, '$.images.qc.status'), '') = 'deferred')
                      OR (
                          p.status IN ('images_generating', 'images_ready', 'awaiting_video_approval')
                          AND json_extract(p.project_json, '$.images.status') = 'paused_daily_neuron_limit'
                          AND json_extract(p.project_json, '$.production.image_generation_mode') = 'background_only'
                          AND COALESCE(json_extract(p.project_json, '$.production.animation_auto_authoring.enabled'), 1) = 1
                          AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.character_bible.characters')), 0) > 0
                          AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                          AND (
                              COALESCE(json_extract(p.project_json, '$.render.status'), '') IN ('', 'failed')
                              OR (
                                  p.status = 'awaiting_video_approval'
                                  AND json_extract(p.project_json, '$.render.status') = 'rendering'
                                  AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                                  AND (
                                      EXISTS (
                                      SELECT 1 FROM json_each(COALESCE(
                                        json_extract(p.project_json, '$.output_profile.required_aspects'),
                                        '["9:16","16:9"]'
                                      )) AS required_aspect
                                      WHERE COALESCE(json_extract(
                                        p.project_json,
                                        '$.render.variants."' || required_aspect.value || '".drive_file_id'
                                      ), '') = ''
                                  )
                                  )
                              )
                          )
                      )
                 )
                 AND (
                      NOT EXISTS (
                          SELECT 1 FROM json_each(json_extract(p.project_json, '$.production.scenes')) AS scene_item
                          WHERE COALESCE(json_extract(scene_item.value, '$.drive_file_id'), '') = ''
                             OR (COALESCE(json_extract(scene_item.value, '$.qc.status'), '') <> 'passed'
                                 AND NOT (json_extract(p.project_json, '$.production.image_generation_mode') = 'background_only'
                                          AND COALESCE(json_extract(scene_item.value, '$.qc.status'), '') = 'deferred'))
                      )
                      OR (
                          p.status IN ('images_generating', 'images_ready', 'awaiting_video_approval')
                          AND json_extract(p.project_json, '$.images.status') = 'paused_daily_neuron_limit'
                          AND json_extract(p.project_json, '$.production.image_generation_mode') = 'background_only'
                          AND COALESCE(json_extract(p.project_json, '$.production.animation_auto_authoring.enabled'), 1) = 1
                          AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.character_bible.characters')), 0) > 0
                          AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                          AND (
                              COALESCE(json_extract(p.project_json, '$.render.status'), '') IN ('', 'failed')
                              OR (
                                  p.status = 'awaiting_video_approval'
                                  AND json_extract(p.project_json, '$.render.status') = 'rendering'
                                  AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                                  AND (
                                      EXISTS (
                                      SELECT 1 FROM json_each(COALESCE(
                                        json_extract(p.project_json, '$.output_profile.required_aspects'),
                                        '["9:16","16:9"]'
                                      )) AS required_aspect
                                      WHERE COALESCE(json_extract(
                                        p.project_json,
                                        '$.render.variants."' || required_aspect.value || '".drive_file_id'
                                      ), '') = ''
                                  )
                                  )
                              )
                          )
                      )
                 )
                 AND EXISTS (SELECT 1 FROM youtube_publish_tokens yt WHERE yt.user_id = p.user_id)
                 AND EXISTS (SELECT 1 FROM google_drive_tokens gd WHERE gd.user_id = p.user_id)
                 AND (
                      json_extract(p.project_json, '$.render.status') IS NULL
                      OR (
                          p.status IN ('images_generating', 'images_ready', 'awaiting_video_approval')
                          AND json_extract(p.project_json, '$.images.status') = 'paused_daily_neuron_limit'
                          AND json_extract(p.project_json, '$.production.image_generation_mode') = 'background_only'
                          AND COALESCE(json_extract(p.project_json, '$.production.animation_auto_authoring.enabled'), 1) = 1
                          AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.character_bible.characters')), 0) > 0
                          AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                          AND (
                              COALESCE(json_extract(p.project_json, '$.render.status'), '') IN ('', 'failed')
                              OR (
                                  p.status = 'awaiting_video_approval'
                                  AND json_extract(p.project_json, '$.render.status') = 'rendering'
                                  AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                                  AND (
                                      EXISTS (
                                      SELECT 1 FROM json_each(COALESCE(
                                        json_extract(p.project_json, '$.output_profile.required_aspects'),
                                        '["9:16","16:9"]'
                                      )) AS required_aspect
                                      WHERE COALESCE(json_extract(
                                        p.project_json,
                                        '$.render.variants."' || required_aspect.value || '".drive_file_id'
                                      ), '') = ''
                                  )
                                  )
                              )
                          )
                      )
                      OR json_extract(p.project_json, '$.render.status') = 'queued'
                      OR (p.status = 'images_ready' AND json_extract(p.project_json, '$.render.status') = 'failed')
                      OR (
                          p.status = 'images_ready'
                          AND json_extract(p.project_json, '$.render.status') = 'blocked'
                          AND json_extract(p.project_json, '$.production.image_generation_mode') = 'background_only'
                          AND COALESCE(json_extract(p.project_json, '$.production.animation_auto_authoring.enabled'), 1) <> 0
                          AND COALESCE(json_array_length(json_extract(p.project_json, '$.production.character_bible.characters')), 0) = 0
                          AND json_extract(p.project_json, '$.images.status') = 'ready'
                          AND json_extract(p.project_json, '$.images.qc.status') = 'deferred'
                          AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                      )
                      OR (
                          p.status = 'video_rejected'
                          AND json_extract(p.project_json, '$.render.status') = 'needs_revision'
                      )
                      OR (
                          p.status = 'awaiting_video_approval'
                          AND json_extract(p.project_json, '$.render.status') = 'rendering'
                          AND datetime(p.updated_at) <= datetime('now', '-10 minutes')
                          AND (
                                  EXISTS (SELECT 1 FROM json_each(COALESCE(json_extract(p.project_json, '$.output_profile.required_aspects'), '["9:16","16:9"]')) AS required_aspect WHERE COALESCE(json_extract(p.project_json, '$.render.variants."' || required_aspect.value || '".drive_file_id'), '') = '')
                              )
                      )
                      OR (
                          p.status = 'metadata_approved'
                          AND json_extract(p.project_json, '$.render.approval_scope') IN ('entire_package','single_video_output','multiple_video_outputs')
                          AND COALESCE(json_extract(p.project_json, '$.render.status'), '') NOT IN ('rendering', 'repair_failed')
                          AND (json_extract(p.project_json, '$.render.status') = 'repair_queued' OR EXISTS (SELECT 1 FROM json_each(COALESCE(json_extract(p.project_json, '$.output_profile.required_aspects'), '["9:16","16:9"]')) AS required_aspect WHERE COALESCE(json_extract(p.project_json, '$.render.variants."' || required_aspect.value || '".drive_file_id'), '') = ''))
                      )
                 )
               ORDER BY CASE
                          WHEN p.status IN ('images_generating', 'images_ready', 'awaiting_video_approval')
                           AND json_extract(p.project_json, '$.images.status') = 'paused_daily_neuron_limit'
                           AND json_extract(p.project_json, '$.production.image_generation_mode') = 'background_only'
                          THEN 0 ELSE 1 END,
                        p.updated_at ASC LIMIT 1""",
        )
    except RuntimeError as exc:
        if "no such table: youtube_publish_tokens" in str(exc) or "no such table: google_drive_tokens" in str(exc):
            print("Publishing migration is still being applied; the scheduled queue will retry on its next run.")
            return
        raise
    rows = pending.get("results") or []
    if not rows:
        diagnostic = d1_query(
            base, database_id, cf_token,
            """SELECT project_id, status,
                      json_extract(project_json, '$.script.status') AS script_status,
                      json_extract(project_json, '$.metadata.status') AS metadata_status,
                      json_extract(project_json, '$.render.status') AS render_status,
                      json_extract(project_json, '$.render.approval_scope') AS render_approval_scope,
                      CASE WHEN json_extract(project_json, '$.render.variants."9:16".drive_file_id') IS NULL OR json_extract(project_json, '$.render.variants."9:16".drive_file_id') = '' THEN 0 ELSE 1 END AS has_shorts_drive_id,
                      CASE WHEN json_extract(project_json, '$.render.variants."16:9".drive_file_id') IS NULL OR json_extract(project_json, '$.render.variants."16:9".drive_file_id') = '' THEN 0 ELSE 1 END AS has_long_drive_id,
                      json_extract(project_json, '$.voice.status') AS voice_status,
                      CASE WHEN json_extract(project_json, '$.voice.file_id') IS NULL OR json_extract(project_json, '$.voice.file_id') = '' THEN 0 ELSE 1 END AS has_voice_file,
                      COALESCE(json_array_length(json_extract(project_json, '$.production.scenes')), 0) AS scene_count,
                      json_extract(project_json, '$.images.status') AS images_status,
                      CASE WHEN EXISTS (SELECT 1 FROM youtube_publish_tokens yt WHERE yt.user_id = projects.user_id) THEN 1 ELSE 0 END AS has_youtube_connection,
                      CASE WHEN EXISTS (SELECT 1 FROM google_drive_tokens gd WHERE gd.user_id = projects.user_id) THEN 1 ELSE 0 END AS has_drive_connection,
                      CASE WHEN EXISTS (SELECT 1 FROM callback_refs c WHERE c.project_id = projects.project_id) THEN 1 ELSE 0 END AS has_callback_ref,
                      json_extract(project_json, '$.production.image_generation_mode') AS image_generation_mode,
                      json_extract(project_json, '$.production.animation_auto_authoring.enabled') AS animation_auto_authoring_enabled,
                      COALESCE(json_array_length(json_extract(project_json, '$.production.character_bible.characters')), 0) AS character_count,
                      json_extract(project_json, '$.images.qc.status') AS image_qc_status,
                      json_extract(project_json, '$.production.scenes[0].qc.status') AS first_scene_qc_status,
                      CASE WHEN datetime(updated_at) <= datetime('now', '-10 minutes') THEN 1 ELSE 0 END AS is_stale_10m,
                      updated_at
               FROM projects
               ORDER BY updated_at DESC LIMIT 15"""
        )
        recent = diagnostic.get("results") or []
        print("No eligible render row. Recent project diagnostics (no secrets or media IDs):")
        for item in recent:
            print(json.dumps(item, separators=(",", ":")))
        return

    row = rows[0]
    project = json.loads(row["project_json"])
    production = project.get("production") or {}
    quota_free_recovery = is_quota_free_background_recovery_eligible(project)
    if quota_free_recovery:
        # This is a render-only engine selection; approved prompts, narration and
        # existing scene checkpoints are preserved verbatim in the source project.
        production["render_engine_mode"] = "quota_free_procedural"
        production["quota_free_recovery"] = {
            "source": "daily_image_quota_pause",
            "provider_generation_bypassed": True,
            "approved_scene_prompts_preserved": True,
            "saved_private_rigs_preferred": True,
            "missing_backgrounds": "local_procedural",
        }
        project["production"] = production
        print("Quota-paused background-only project qualified for safe owned-renderer recovery.", flush=True)
    animation_project = production.get("animation_project") or {}
    image_less = isinstance(animation_project, dict) and animation_project.get("image_less_mode") is True
    has_animation_scenes = isinstance(animation_project.get("scenes"), list) and bool(animation_project["scenes"])
    has_rig_assets = has_owned_rig_assets(production)

    if (not image_less and (not has_animation_scenes or not has_rig_assets)
            and not can_auto_author_owned_animation(production)):
        if needs_character_asset_stage(production):
            print("Owned 2D rig assets are missing; starting the resumable private-Drive character asset stage.", flush=True)
            try:
                with TemporaryDirectory(prefix="untraced-character-assets-") as directory:
                    result = generate_character_assets_for_project(project, Path(directory) / "character_assets")
            except FreeWorkersAIQuotaExceeded as exc:
                worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
                render_token = os.environ.get("RENDER_RUNNER_TOKEN", "")
                if worker_url and render_token:
                    try:
                        paused = request_json(
                            worker_url + "/internal/character-asset-event", render_token,
                            method="POST",
                            payload={
                                "project_id": str(row.get("project_id") or ""),
                                "user_id": str(row.get("user_id") or ""),
                                "event": "quota_exhausted",
                                "quota": exc.quota,
                            },
                        )
                        print(json.dumps(paused), flush=True)
                    except RuntimeError as pause_error:
                        print("Could not persist character asset quota pause: " + str(pause_error)[:400], flush=True)
                print(json.dumps({
                    "ok": False, "project_id": row.get("project_id"),
                    "stage": "character_assets", "status": "paused_daily_neuron_limit",
                    "provider": "Cloudflare Workers AI FLUX.2 Klein 4B",
                    "quota": exc.quota, "paid_fallback": False,
                    "saved_drive_checkpoints_preserved": True,
                }), flush=True)
                return
            except Exception as exc:
                worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
                render_token = os.environ.get("RENDER_RUNNER_TOKEN", "")
                if worker_url and render_token:
                    try:
                        failed = request_json(
                            worker_url + "/internal/character-asset-event", render_token,
                            method="POST",
                            payload={
                                "project_id": str(row.get("project_id") or ""),
                                "user_id": str(row.get("user_id") or ""),
                                "event": "failed",
                                "error": str(exc)[:500],
                            },
                        )
                        print(json.dumps(failed), flush=True)
                    except RuntimeError as event_error:
                        print("Could not persist character asset failure: " + str(event_error)[:400], flush=True)
                print(json.dumps({
                    "ok": False, "project_id": row.get("project_id"),
                    "stage": "character_assets", "status": "failed",
                    "reason": str(exc)[:500], "paid_fallback": False,
                    "saved_drive_checkpoints_preserved": True,
                }), flush=True)
                return
            print(json.dumps({
                "ok": True, "project_id": row.get("project_id"),
                "stage": "character_assets", "status": result.get("status"),
                "character_count": result.get("character_count"),
                "generation_calls": result.get("generation_calls"),
                "resumed_assets": sum(int(item.get("resumed_assets", 0)) for item in result.get("character_packs", [])),
                "private_drive": True, "no_paid_fallback": True,
            }), flush=True)
            return
        print(
            "Render safely blocked: character packs are complete or unavailable, but the "
            "script-to-rig animation project/asset manifest is still missing. No slideshow fallback.",
            flush=True,
        )
        return

    callback_ref = str(row.get("callback_ref") or "")
    chat_id = int(row.get("user_id") or 0)
    if not callback_ref or not chat_id:
        raise RuntimeError(f"Project {row.get('project_id')} is missing callback_ref or user_id.")

    now = datetime.now(timezone.utc).isoformat()
    render_state = project.get("render") or {}
    if project.get("status") == "images_ready" and render_state.get("status") == "failed":
        render_state = {
            **render_state,
            "queue_retry_count": int(render_state.get("queue_retry_count") or 0) + 1,
            "last_queue_retry_at": now,
        }
        project["render"] = render_state
    variants_state = render_state.get("variants") or {}
    repair_only = (
        project.get("status") == "metadata_approved"
        and render_state.get("approval_scope") in ("entire_package", "single_video_output", "multiple_video_outputs")
        and (project.get("metadata") or {}).get("status") == "approved"
        and (render_state.get("status") == "repair_queued"
             or has_missing_required_render_variant(variants_state, required_render_aspects(project)))
    )
    if repair_only:
        project["updated_at"] = now
        project["render"] = {
            **(project.get("render") or {}),
            "status": "rendering",
            "runner": "GitHub Actions scheduled D1 queue",
            "repair_started_at": now,
        }
        claimed = d1_query(
            base, database_id, cf_token,
            """UPDATE projects SET updated_at = ?, project_json = ?
               WHERE project_id = ? AND status = 'metadata_approved'
                 AND json_extract(project_json, '$.render.approval_scope') IN ('entire_package','single_video_output','multiple_video_outputs')
                 AND COALESCE(json_extract(project_json, '$.render.status'), '') NOT IN ('rendering', 'repair_failed')
                 AND (json_extract(project_json, '$.render.status') = 'repair_queued' OR EXISTS (SELECT 1 FROM json_each(COALESCE(json_extract(project_json, '$.output_profile.required_aspects'), '["9:16","16:9"]')) AS required_aspect WHERE COALESCE(json_extract(project_json, '$.render.variants."' || required_aspect.value || '".drive_file_id'), '') = ''))
               RETURNING project_id""",
            [now, json.dumps(project, separators=(",", ":")), row["project_id"]],
        )
    else:
        project["status"] = "awaiting_video_approval"
        project["updated_at"] = now
        existing_variants = render_state.get("variants") if isinstance(render_state.get("variants"), dict) else {}
        pending_variants = pending_render_variants(existing_variants, required_render_aspects(project))
        project["render"] = {
            **render_state,
            "status": "rendering",
            "runner": "GitHub Actions scheduled D1 queue",
            "started_at": now,
            "variants": pending_variants,
        }
        claimed = d1_query(
            base,
            database_id,
            cf_token,
            """UPDATE projects SET status = ?, updated_at = ?, project_json = ?
               WHERE project_id = ?
                 AND NOT EXISTS (
                     SELECT 1 FROM studio_jobs active_render
                     WHERE active_render.project_id = projects.project_id
                       AND active_render.stage IN ('story_render', 'reel_creator_render')
                       AND active_render.status = 'running'
                       AND (active_render.lease_expires_at IS NULL OR julianday(active_render.lease_expires_at) > julianday('now'))
                 )
                 AND (
                      status <> 'images_ready'
                      OR COALESCE(json_extract(project_json, '$.render.status'), '') <> 'failed'
                      OR COALESCE(json_extract(project_json, '$.render.queue_retry_count'), 0) < 3
                 )
                 AND (
                      status IN ('images_ready', 'video_rejected')
                      OR (
                          status IN ('images_generating', 'images_ready')
                          AND json_extract(project_json, '$.images.status') = 'paused_daily_neuron_limit'
                          AND json_extract(project_json, '$.production.image_generation_mode') = 'background_only'
                          AND COALESCE(json_extract(project_json, '$.production.animation_auto_authoring.enabled'), 1) = 1
                          AND COALESCE(json_array_length(json_extract(project_json, '$.production.character_bible.characters')), 0) > 0
                          AND datetime(updated_at) <= datetime('now', '-10 minutes')
                          AND COALESCE(json_extract(project_json, '$.render.status'), '') IN ('', 'failed')
                      )
                      OR (status = 'awaiting_video_approval'
                          AND (
                              json_extract(project_json, '$.render.status') = 'queued'
                              OR (
                                  json_extract(project_json, '$.render.status') = 'rendering'
                                  AND datetime(updated_at) <= datetime('now', '-10 minutes')
                                  AND (
                                      EXISTS (SELECT 1 FROM json_each(COALESCE(json_extract(project_json, '$.output_profile.required_aspects'), '["9:16","16:9"]')) AS required_aspect WHERE COALESCE(json_extract(project_json, '$.render.variants."' || required_aspect.value || '".drive_file_id'), '') = '')
                                  )
                              )
                          )))
               RETURNING project_id""",
            ["awaiting_video_approval", now, json.dumps(project, separators=(",", ":")), row["project_id"]],
        )
    if not claimed.get("results"):
        print(f"Project {row['project_id']} was claimed by another render worker.")
        return

    payload = {
        "project": build_render_payload_project(project),
        "chat_id": chat_id,
        "callback_ref": callback_ref,
        "aspects": render_aspects_for_project(project),
        "repair_only": repair_only,
    }
    os.environ["UNTRACED_RENDER_PAYLOAD"] = json.dumps(payload, separators=(",", ":"))
    try:
        # Dialogue projects require the pinned CPU-only Mithi runtime. Install lazily
        # so image-only projects do not pay the dependency/model download cost.
        ensure_mithi_edge_runtime(project)
        # UNTRACED story narration/dialogue uses the free Mithi Edge voice.
        # Do not fetch or initialize the owner's private voice or ZONOS3 runtime.
        # Import from the render-runner directory without changing the repository files.
        sys.path.insert(0, str(ROOT / "render-runner"))
        import github_actions_render
        delivery = github_actions_render.main()
        delivered_at = datetime.now(timezone.utc).isoformat()
        if repair_only:
            variants = delivery.get("variants") if isinstance(delivery, dict) else None
            expected = set(render_aspects_for_project(project))
            uploaded = {item.get("aspect") for item in (variants or []) if item.get("drive_file_id")}
            if uploaded != expected:
                raise RuntimeError("Private Drive repair did not save all required video variants.")
            # Persist the newly uploaded Drive IDs into the canonical project JSON.
            # Preserve any existing per-variant metadata while replacing stale/missing asset IDs.
            persisted_variants = dict(variants_state)
            for item in variants:
                aspect = item["aspect"]
                persisted_variants[aspect] = {
                    **(persisted_variants.get(aspect) or {}),
                    "status": "uploaded",
                    "drive_file_id": item["drive_file_id"],
                    "size_mb": item.get("size_mb"),
                }
            d1_query(
                base, database_id, cf_token,
                """UPDATE projects
                   SET updated_at = ?,
                       project_json = json_set(
                           project_json,
                           '$.render.status', 'approved',
                           '$.render.variants', json(?),
                           '$.render.repair_only', json('false'),
                           '$.render.repair_completed_at', ?,
                           '$.render.repair_error', NULL,
                           '$.updated_at', ?
                       )
                   WHERE project_id = ? AND status = 'metadata_approved'
                     AND json_extract(project_json, '$.render.status') = 'rendering'""",
                [delivered_at, json.dumps(persisted_variants, separators=(",", ":")),
                 delivered_at, delivered_at, row["project_id"]],
            )
            worker_url = os.environ.get("UNTRACED_WORKER_URL", "").rstrip("/")
            render_token = os.environ.get("RENDER_RUNNER_TOKEN", "")
            if not worker_url or not render_token:
                raise RuntimeError("Automatic YouTube publishing queue is not configured.")
            auto_publish = request_json(
                worker_url + "/internal/auto-publish", render_token, method="POST",
                payload={"project_id": row["project_id"], "user_id": str(row["user_id"])},
            )
            if not auto_publish.get("ok") or not auto_publish.get("approval_required"):
                raise RuntimeError("Final Publish approval prompt was not confirmed: " + str(auto_publish))
            notice_text = (
                "✅ UNTRACED PRIVATE DRIVE REPAIR COMPLETE\\n"
                f"Project: {row['project_id']}\\n"
                "Saved privately: 9:16 YouTube Shorts/Reels, 16:9 YouTube Long, 4:5 archive.\\n"
                "Your video approvals and metadata were preserved. No video was published. A separate APPROVE PUBLISH request was sent to Telegram."
            )
            notice = urllib.request.Request(
                f"https://api.telegram.org/bot{telegram_token}/sendMessage",
                data=json.dumps({"chat_id": chat_id, "text": notice_text}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(notice, timeout=30) as response:
                response.read()
        else:
            previews = delivery.get("telegram_videos") if isinstance(delivery, dict) else None
            validate_telegram_preview_delivery(previews, required_render_aspects(project))
            # Merge delivery fields into the latest D1 JSON so a fast Telegram
            # approval click cannot be overwritten by this runner's stale snapshot.
            d1_query(
                base, database_id, cf_token,
                """UPDATE projects
                   SET updated_at = ?,
                       project_json = json_set(
                           project_json,
                           '$.render.status', 'delivered_for_approval',
                           '$.render.runner', 'GitHub Actions scheduled D1 queue',
                           '$.render.delivered_at', ?,
                           '$.render.telegram_video_file_id', ?,
                           '$.render.telegram_videos', json(?),
                           '$.render.scene_count', ?,
                           '$.updated_at', ?
                       )
                   WHERE project_id = ? AND status = 'awaiting_video_approval'""",
                [
                    delivered_at, delivered_at, delivery.get("telegram_video_file_id"),
                    json.dumps(delivery["telegram_videos"], separators=(",", ":")),
                    delivery["scene_count"], delivered_at, row["project_id"],
                ],
            )
    except Exception as exc:
        # Keep the full failing call site in Actions logs; Telegram's short error
        # string alone cannot distinguish malformed nested project fields.
        traceback_text = traceback.format_exc()
        print("UNTRACED_RENDER_TRACEBACK_START", flush=True)
        print(traceback_text, flush=True)
        print("UNTRACED_RENDER_TRACEBACK_END", flush=True)
        failed_at = datetime.now(timezone.utc).isoformat()
        if repair_only:
            d1_query(
                base, database_id, cf_token,
                """UPDATE projects
                   SET updated_at = ?,
                       project_json = json_set(
                           project_json,
                           '$.render.status', 'repair_failed',
                           '$.render.repair_error', ?,
                           '$.render.repair_failed_at', ?,
                           '$.updated_at', ?
                       )
                   WHERE project_id = ? AND status = 'metadata_approved'
                     AND json_extract(project_json, '$.render.status') = 'rendering'""",
                [failed_at, str(exc)[:500], failed_at, failed_at, row["project_id"]],
            )
        else:
            project["render"] = {
                **(project.get("render") or {}),
                "status": "failed",
                "runner": "GitHub Actions scheduled D1 queue",
                "error": str(exc)[:500],
                "failed_at": failed_at,
            }
            project["updated_at"] = failed_at
            d1_query(
                base, database_id, cf_token,
                "UPDATE projects SET status = 'images_ready', updated_at = ?, project_json = ? WHERE project_id = ? AND status = 'awaiting_video_approval'",
                [failed_at, json.dumps(project, separators=(",", ":")), row["project_id"]],
            )
            # Release the event-driven Studio job as soon as this runner has failed.
            render_job_id = str((project.get("render") or {}).get("job_id") or "")
            if render_job_id:
                d1_query(
                    base, database_id, cf_token,
                    """UPDATE studio_jobs
                       SET status = 'failed', error_code = 'render_failed',
                           error_message = ?, lease_expires_at = NULL, updated_at = ?
                       WHERE job_id = ? AND project_id = ?
                         AND status IN ('running', 'cancel_requested')""",
                    [str(exc)[:700], failed_at, render_job_id, row["project_id"]],
                )
                d1_query(
                    base, database_id, cf_token,
                    """UPDATE studio_projects
                       SET current_job_id = NULL, last_error = ?, updated_at = ?
                       WHERE project_id = ? AND current_job_id = ?""",
                    [str(exc)[:700], failed_at, row["project_id"], render_job_id],
                )
        notice = urllib.request.Request(
            f"https://api.telegram.org/bot{telegram_token}/sendMessage",
            data=json.dumps({
                "chat_id": chat_id,
                "text": f"UNTRACED RENDER FAILED\\nProject: {row['project_id']}\\n{str(exc)[:350]}\\nTrace: {traceback_text[-1800:]}",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(notice, timeout=30) as response:
                response.read()
        except Exception as notify_error:
            print(f"Could not notify Telegram: {notify_error}", flush=True)
        raise


if __name__ == "__main__":
    main()
