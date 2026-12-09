"""Outbound Kaggle poller for the UNTRACED authenticated ComfyUI scene queue.

Runs beside a local ComfyUI server on the Kaggle GPU notebook. It never exposes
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
    boundary = "----UNTRACEDKaggle" + hashlib.sha256(os.urandom(32)).hexdigest()[:24]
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


def run() -> None:
    queue_url = os.environ["UNTRACED_QUEUE_URL"].rstrip("/")
    token = os.environ["UNTRACED_COMFYUI_WORKER_TOKEN"].strip()
    comfy_url = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188")
    comfy_token = os.environ.get("COMFYUI_API_TOKEN", "local-loopback-only")
    workflow = os.environ["COMFYUI_API_WORKFLOW"]
    poll_seconds = max(2, int(os.environ.get("UNTRACED_POLL_SECONDS", "5")))
    provider = ComfyUISceneImageProvider(comfy_url, workflow, comfy_token, timeout_seconds=900)

    print("UNTRACED Kaggle worker started; ComfyUI URL:", comfy_url)
    while True:
        try:
            claim = json.loads(_request(queue_url + "/internal/comfyui/claim", token))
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
                    output = str(Path(tmp) / f"scene_{int(job['scene_number']):04d}.png")
                    result = provider.generate(
                        {"scene": job["scene_number"], "image_prompt": job["prompt"]},
                        refs, output,
                    )
                    # Cloudflare's private scene-image uploader stores JPEG metadata;
                    # normalize the ComfyUI frame before upload so bytes and MIME agree.
                    from PIL import Image
                    import io
                    with Image.open(result["image_path"]) as frame:
                        width, height = frame.size
                        if height <= 0 or abs((width / height) - (9 / 16)) > 0.01:
                            raise ValueError(
                                f"ComfyUI scene frame must be vertical 9:16; received {width}x{height}"
                            )
                        converted = io.BytesIO()
                        frame.convert("RGB").save(converted, format="JPEG", quality=92, optimize=True)
                        image_bytes = converted.getvalue()
                    mime = _mime(image_bytes)
                    if mime != "image/jpeg":
                        raise ValueError("Scene frame could not be normalized to JPEG")
                    fields = {"job_id": job_id, "claim_token": claim_token}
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
        except Exception as exc:
            print("Queue poll failed:", str(exc)[:300])
            time.sleep(max(poll_seconds, 10))


if __name__ == "__main__":
    run()
