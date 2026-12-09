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
        headers={"Authorization": "Bearer " + token, "Content-Type": content_type},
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
