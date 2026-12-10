"""Outbound ComfyUI queue worker for the UNTRACED authenticated ComfyUI scene queue.

Runs beside a local ComfyUI server on the temporary GPU runtime. It never exposes
ComfyUI to the internet: only this agent makes outbound HTTPS requests to the
Cloudflare queue and ComfyUI stays on 127.0.0.1.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from services.comfyui_scene_image_provider import ComfyUISceneImageProvider


def _request(url: str, token: str, method: str = "GET", data: bytes | None = None,
             content_type: str = "application/json", timeout: int = 60) -> bytes:
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": content_type,
            # Cloudflare blocks Python-urllib default fingerprints (1010) on workers.dev.
            # Match the already-verified Colab requests probe user agent.
            "User-Agent": "python-requests/2.32.3",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", "replace")
        raise RuntimeError(f"UNTRACED queue HTTP {exc.code}: {detail}") from exc


def _multipart(fields: dict[str, str], file_bytes: bytes, filename: str, mime: str) -> tuple[bytes, str]:
    boundary = "----UNTRACEDQueue" + hashlib.sha256(os.urandom(32)).hexdigest()[:24]
    chunks: list[bytes] = []
    for key, value in fields.items():
        chunks.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n").encode())
    safe_name = "scene_keyframe." + {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]
    chunks.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{safe_name}\"\r\nContent-Type: {mime}\r\n\r\n").encode())
    chunks.append(file_bytes)
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(chunks), boundary


def _mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("ComfyUI produced an unsupported image signature")


def _build_reference_contact_sheet(reference_paths: list[str], output_path: str | Path) -> str:
    from PIL import Image, ImageOps

    paths = list(reference_paths[:4])
    if not paths:
        canvas = Image.new("RGB", (512, 512), (96, 96, 96))
    else:
        columns = 1 if len(paths) == 1 else 2
        rows = (len(paths) + columns - 1) // columns
        canvas = Image.new("RGB", (columns * 512, rows * 512), (28, 28, 28))
        for index, path in enumerate(paths):
            with Image.open(path) as source:
                frame = ImageOps.contain(source.convert("RGB"), (464, 464))
            x = (index % columns) * 512 + (512 - frame.width) // 2
            y = (index // columns) * 512 + (512 - frame.height) // 2
            canvas.paste(frame, (x, y))
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(target, format="PNG", optimize=True)
    return str(target)


def _normalize_scene_jpeg(image_path: str | Path) -> bytes:
    """Return a full-bleed 9:16 JPEG, cropping portrait inputs only.

    Slightly wider portrait outputs (for example SDXL 3:4) are center-cropped
    to the requested vertical canvas. Landscape/square inputs fail closed so
    the worker never silently turns a landscape composition into a portrait.
    """
    from PIL import Image, ImageOps
    import io

    with Image.open(image_path) as source:
        width, height = source.size
        if width <= 0 or height <= 0:
            raise ValueError("ComfyUI returned an image with invalid dimensions")
        ratio = width / height
        target_ratio = 9 / 16
        if abs(ratio - target_ratio) > 0.01:
            if ratio <= target_ratio or ratio > 0.90:
                raise ValueError(
                    f"ComfyUI scene frame must be portrait (9:16 or crop-safe portrait); received {width}x{height}"
                )
            # Crop excess horizontal area only; no black bars or stretching.
            target_width = max(1, int(round(height * target_ratio)))
            left = max(0, (width - target_width) // 2)
            source = source.crop((left, 0, left + target_width, height))
        frame = ImageOps.fit(source.convert("RGB"), (576, 1024), method=Image.Resampling.LANCZOS)
        converted = io.BytesIO()
        frame.save(converted, format="JPEG", quality=92, optimize=True)
        return converted.getvalue()


def _character_worker_ready() -> tuple[bool, str]:
    required = (
        "UNTRACED_COMFYUI_URL", "UNTRACED_COMFYUI_WORKFLOW",
        "UNTRACED_COMFYUI_INPUT_DIR", "UNTRACED_COMFYUI_CACHE_DIR",
        "UNTRACED_COMFYUI_NODE_IDS", "UNTRACED_COMFYUI_OUTPUT_NODE",
    )
    missing = [name for name in required if not os.environ.get(name, "").strip()]
    if missing:
        return False, "missing local GPU image-generation settings: " + ", ".join(missing)
    if not (os.environ.get("RENDER_RUNNER_TOKEN", "").strip()
            or os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()):
        return False, "missing private Drive checkpoint authentication secret"
    return True, ""


def _process_character_job(queue_url: str, token: str, job: dict) -> None:
    import sys
    import hashlib
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[1]
    runner_dir = repo_root / "render-runner"
    if str(runner_dir) not in sys.path:
        sys.path.insert(0, str(runner_dir))
    from character_asset_stage import (
        generate_character_assets_for_project, recheck_existing_character_rig_for_project,
    )

    job_payload = job.get("payload") or {}
    project = job_payload.get("project")
    if not isinstance(project, dict):
        raise ValueError("Character queue payload is missing its approved project.")
    if str(project.get("project_id") or "") != str(job.get("project_id") or ""):
        raise ValueError("Character queue project identity mismatch.")
    # The authenticated ComfyUI queue token is also accepted by the private
    # character-asset endpoints, so Colab does not need a second OAuth secret.
    render_token = os.environ.get("RENDER_RUNNER_TOKEN", "").strip() or token
    os.environ["RENDER_RUNNER_TOKEN"] = render_token
    os.environ["UNTRACED_WORKER_URL"] = queue_url

    if job_payload.get("qc_only") is True:
        character_id = str(job_payload.get("character_id") or "")
        if not character_id:
            raise ValueError("QC-only character job requires one explicit character_id.")
        with tempfile.TemporaryDirectory(prefix="untraced_character_qc_only_") as tmp:
            report = recheck_existing_character_rig_for_project(
                project, character_id, Path(tmp) / "existing_rig",
            )
        event = "qc_passed" if report.get("status") == "passed" else "qc_failed"
        callback = {
            "project_id": str(project.get("project_id") or ""),
            "user_id": str(project.get("owner_user_id") or ""),
            "event": event,
            "character_id": character_id,
            "error": "" if event == "qc_passed" else "Existing rig did not pass independent visual QC.",
            "qc_report": report,
        }
        _request(
            queue_url + "/internal/character-asset-event", token,
            "POST", json.dumps(callback).encode("utf-8"), timeout=60,
        )
        result = {"status": report.get("status"), "qc_only": True, "assets_generated": 0}
    else:
        os.environ["UNTRACED_IMAGE_FORGE_MODE"] = "local_comfyui"
        with tempfile.TemporaryDirectory(prefix="untraced_character_gpu_") as tmp:
            result = generate_character_assets_for_project(
                project, Path(tmp) / "character_assets"
            )
    payload = json.dumps({
        "job_id": str(job["job_id"]),
        "claim_token": str(job["claim_token"]),
        "result": {
            "status": result.get("status"),
            "character_count": len(((project.get("production") or {}).get("character_bible") or {}).get("characters") or []),
            "storage": result.get("storage"),
            "qc_only": bool(result.get("qc_only")),
            "assets_generated": int(result.get("assets_generated") or 0),
            "paid_services_allowed": False,
            "existing_scene_images_modified": False,
        },
    }).encode("utf-8")
    _request(
        queue_url + "/internal/comfyui/character/complete", token,
        "POST", payload, timeout=60,
    )


def _claim_character_job(queue_url: str, token: str, project_id: str) -> dict | None:
    url = queue_url + "/internal/comfyui/character/claim?" + urllib.parse.urlencode(
        {"project_id": project_id}
    )
    result = json.loads(_request(url, token))
    return result.get("job")


def _report_character_qc_failure(queue_url: str, token: str, job: dict, error: Exception) -> bool:
    report = getattr(error, "report", None)
    if not isinstance(report, dict):
        return False
    payload = json.dumps({
        "project_id": str(job.get("project_id") or ""),
        "user_id": str(job.get("user_id") or ""),
        "event": "qc_failed",
        "character_id": str(report.get("character_id") or ""),
        "error": str(error)[:500],
        "qc_report": report,
    }).encode("utf-8")
    _request(
        queue_url + "/internal/character-asset-event", token,
        "POST", payload, timeout=45,
    )
    return True


def _fail_character_job(
    queue_url: str, token: str, job: dict, error: Exception, *, terminal: bool = False
) -> None:
    payload = json.dumps({
        "job_id": str(job.get("job_id") or ""),
        "claim_token": str(job.get("claim_token") or ""),
        "error": str(error)[:500],
        "terminal": terminal,
    }).encode("utf-8")
    _request(
        queue_url + "/internal/comfyui/character/fail", token,
        "POST", payload, timeout=30,
    )


def run() -> None:
    queue_url = os.environ["UNTRACED_QUEUE_URL"].rstrip("/")
    token = os.environ["UNTRACED_COMFYUI_WORKER_TOKEN"].strip()
    comfy_url = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188")
    comfy_token = os.environ.get("COMFYUI_API_TOKEN", "local-loopback-only")
    workflow = os.environ["COMFYUI_API_WORKFLOW"]
    poll_seconds = max(2, int(os.environ.get("UNTRACED_POLL_SECONDS", "5")))
    project_id = os.environ.get("UNTRACED_PROJECT_ID", "").strip()
    max_jobs = max(0, int(os.environ.get("UNTRACED_MAX_JOBS", "0")))
    test_mode = os.environ.get("UNTRACED_TEST_MODE", "0").strip() == "1"
    if max_jobs and not project_id:
        raise RuntimeError("UNTRACED_PROJECT_ID is required when UNTRACED_MAX_JOBS is set.")
    if not project_id:
        raise RuntimeError("UNTRACED_PROJECT_ID is required; refusing to claim from the global queue.")
    provider = ComfyUISceneImageProvider(comfy_url, workflow, comfy_token, timeout_seconds=900)

    claimed_jobs = 0
    print("UNTRACED ComfyUI queue worker started; project:", project_id, "max jobs:", max_jobs or "unlimited", "test mode:", test_mode)
    while True:
        try:
            # Character rig jobs take priority after the scene-image checkpoint stage.
            # They run the existing resumable stage locally; no hosted image/QC API fallback.
            character_ready, character_reason = _character_worker_ready()
            if character_ready:
                character_job = _claim_character_job(queue_url, token, project_id)
                if character_job:
                    print("Claimed Colab GPU character asset job:", character_job.get("job_id"), flush=True)
                    try:
                        _process_character_job(queue_url, token, character_job)
                        print("Character references and rig packs completed; Drive checkpoints preserved.", flush=True)
                    except Exception as character_error:
                        terminal_qc = False
                        try:
                            terminal_qc = _report_character_qc_failure(
                                queue_url, token, character_job, character_error
                            )
                        except Exception as qc_callback_error:
                            print("Could not report visual QC decision:", str(qc_callback_error)[:200])
                        try:
                            _fail_character_job(
                                queue_url, token, character_job, character_error,
                                terminal=terminal_qc,
                            )
                        except Exception as callback_error:
                            print("Could not report character job failure:", str(callback_error)[:200])
                        print(
                            "Character GPU job requires manual QC review:" if terminal_qc else "Character GPU job failed:",
                            str(character_error)[:400], flush=True
                        )
                    claimed_jobs += 1
                    if max_jobs and claimed_jobs >= max_jobs:
                        print("TEST LIMIT REACHED: processed one scoped queue job; worker exiting.", flush=True)
                        return
                    continue
            else:
                print("Character queue idle until local GPU QC is configured:", character_reason, flush=True)

            claim_url = queue_url + "/internal/comfyui/claim?" + urllib.parse.urlencode({"project_id": project_id})
            claim = json.loads(_request(claim_url, token))
            job = claim.get("job")
            if not job:
                time.sleep(poll_seconds)
                continue
            job_id = str(job["job_id"])
            claim_token = str(job["claim_token"])
            print(f"Claimed project scene {job['scene_number']} (job {job_id})")
            try:
                refs: list[str] = []
                for file_id in job.get("reference_drive_file_ids", []):
                    query = urllib.parse.urlencode({
                        "project_id": job["project_id"], "user_id": job["user_id"], "file_id": file_id,
                    })
                    raw = _request(queue_url + "/internal/comfyui/reference?" + query, token)
                    suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(
                        _mime(raw), ""
                    )
                    if not suffix:
                        raise ValueError("Character reference image is invalid")
                    temp = tempfile.NamedTemporaryFile(prefix="untraced_ref_", suffix=suffix, delete=False)
                    temp.write(raw)
                    temp.close()
                    refs.append(temp.name)

                with tempfile.TemporaryDirectory(prefix="untraced_scene_") as tmp:
                    # A single contact sheet supports scenes with 0–4 characters
                    # while keeping one stable IP-Adapter node in the exported workflow.
                    reference_sheet = _build_reference_contact_sheet(
                        refs, Path(tmp) / "canonical_character_contact_sheet.png"
                    )
                    output = str(Path(tmp) / f"scene_{int(job['scene_number']):04d}.png")
                    result = provider.generate(
                        {
                            "scene": job["scene_number"], "image_prompt": job["prompt"],
                            "character_reference_weight": 0.72 if refs else 0.0,
                        },
                        [reference_sheet], output,
                    )
                    # Cloudflare stores JPEG metadata; validate vertical 9:16 and normalize.
                    image_bytes = _normalize_scene_jpeg(result["image_path"])
                    mime = _mime(image_bytes)
                    if mime != "image/jpeg":
                        raise ValueError("Scene frame could not be normalized to JPEG")
                    fields = {"job_id": job_id, "claim_token": claim_token}
                    if test_mode:
                        fields["test_mode"] = "1"
                    body, boundary = _multipart(fields, image_bytes, "scene_keyframe", mime)
                    done = json.loads(_request(
                        queue_url + "/internal/comfyui/complete", token, "POST", body,
                        f"multipart/form-data; boundary={boundary}", timeout=120,
                    ))
                    print("Scene delivered:", done.get("status"), "visual QC remains pending")
            except Exception as exc:
                message = str(exc)[:500]
                payload = json.dumps({"job_id": job_id, "claim_token": claim_token, "error": message}).encode()
                try:
                    _request(queue_url + "/internal/comfyui/fail", token, "POST", payload, timeout=30)
                except Exception as callback_error:
                    print("Could not report failed job:", str(callback_error)[:200])
                print("Scene failed:", message)
            finally:
                for path in locals().get("refs", []):
                    try:
                        Path(path).unlink(missing_ok=True)
                    except OSError:
                        pass
                claimed_jobs += 1
                if max_jobs and claimed_jobs >= max_jobs:
                    print("TEST LIMIT REACHED: processed one scoped scene; worker exiting without resuming the full project.")
                    return
        except Exception as exc:
            print("Queue poll failed:", str(exc)[:300])
            time.sleep(max(poll_seconds, 10))


if __name__ == "__main__":
    run()
