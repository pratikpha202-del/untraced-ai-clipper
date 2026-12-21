#!/usr/bin/env python3
"""UNTRACED CPU-only Reels Studio.

Uses FFmpeg + OpenCV/NumPy/Pillow locally on a GitHub-hosted CPU runner.
Drive sync uses a Google service account shared into the user's Reels_Studio
folder. Edge TTS is free-to-use network TTS; eSpeak is the offline fallback.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
DRIVE_ROOT = ROOT / "Reels_Studio"
RAW = DRIVE_ROOT / "raw_videos"
STYLE = DRIVE_ROOT / "style_reference"
EXPORT = DRIVE_ROOT / "export"
WIDTH, HEIGHT, FPS = 1080, 1920, 24
LANG_VOICES = {
    "mr": ("mr-IN-AarohiNeural", "mr-IN-ManoharNeural"),
    "hi": ("hi-IN-SwaraNeural", "hi-IN-MadhurNeural"),
    "en": ("en-IN-NeerjaNeural", "en-IN-PrabhatNeural"),
}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".ogg", ".aac"}


def run(command: list[str], *, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(command, check=True, text=True, capture_output=capture)


def ensure_dirs() -> None:
    for folder in (RAW, STYLE, EXPORT):
        folder.mkdir(parents=True, exist_ok=True)


def probe(path: Path) -> dict[str, Any]:
    result = run(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                  "-of", "json", str(path)])
    data = json.loads(result.stdout)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    return {
        "duration": float(data.get("format", {}).get("duration", 0) or 0),
        "width": int(video.get("width", 0) or 0),
        "height": int(video.get("height", 0) or 0),
        "fps": _fraction(video.get("avg_frame_rate", "0/1")),
        "has_audio": bool(audio),
    }


def _fraction(value: str) -> float:
    try:
        a, b = value.split("/", 1)
        return float(a) / max(float(b), 1.0)
    except Exception:
        return 0.0


def _audio_energy(path: Path) -> dict[str, float]:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav = Path(tmp.name)
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-vn",
                        "-ac", "1", "-ar", "8000", str(wav)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        import wave
        with wave.open(str(wav), "rb") as f:
            raw = f.readframes(f.getnframes())
            rate = f.getframerate()
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size == 0:
            return {"rms_mean": 0.0, "rms_peak": 0.0}
        chunk = max(1, rate // 4)
        rms = [float(np.sqrt(np.mean(samples[i:i + chunk] ** 2)))
               for i in range(0, len(samples), chunk) if len(samples[i:i + chunk])]
        return {"rms_mean": round(float(np.mean(rms)), 5),
                "rms_peak": round(float(np.max(rms)), 5)}
    except Exception:
        return {"rms_mean": 0.0, "rms_peak": 0.0}
    finally:
        wav.unlink(missing_ok=True)


def _motion_profile(path: Path) -> dict[str, float]:
    cap = cv2.VideoCapture(str(path))
    ok, previous = cap.read()
    if not ok:
        cap.release()
        return {"motion_magnitude": 0.0, "zoom_change": 0.0}
    previous = cv2.cvtColor(cv2.resize(previous, (320, 180)), cv2.COLOR_BGR2GRAY)
    motions: list[float] = []
    scales: list[float] = []
    index = 0
    while index < 24:
        ok, frame = cap.read()
        if not ok:
            break
        gray = cv2.cvtColor(cv2.resize(frame, (320, 180)), cv2.COLOR_BGR2GRAY)
        flow = cv2.calcOpticalFlowFarneback(previous, gray, None, 0.5, 2, 15, 2, 5, 1.1, 0)
        mag, _ = cv2.cartToPolar(flow[..., 0], flow[..., 1])
        motions.append(float(np.mean(mag)))
        scales.append(float(np.std(gray)) / max(float(np.std(previous)), 1.0))
        previous = gray
        index += 1
    cap.release()
    return {
        "motion_magnitude": round(float(np.mean(motions)) if motions else 0.0, 4),
        "zoom_change": round(float(np.mean(np.abs(np.asarray(scales) - 1))) if scales else 0.0, 4),
    }


def _caption_region(path: Path) -> str:
    cap = cv2.VideoCapture(str(path))
    ok, frame = cap.read()
    cap.release()
    if not ok:
        return "lower_third"
    gray = cv2.cvtColor(cv2.resize(frame, (360, 640)), cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 80, 160)
    bands = {
        "upper": edges[:160].mean(),
        "middle": edges[160:480].mean(),
        "lower_third": edges[480:].mean(),
    }
    # Text/graphic edge density is only a heuristic; user can edit style_sheet.json.
    return max(bands, key=bands.get)


def analyze_style(reference_dir: Path = STYLE, output: Path | None = None) -> dict[str, Any]:
    files = sorted(p for p in reference_dir.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
    if not files:
        raise RuntimeError("No reference videos found in Reels_Studio/style_reference/. Add at least one MP4/MOV.")
    durations, cuts, motions, zooms, energies, regions = [], [], [], [], [], []
    for path in files:
        meta = probe(path)
        if meta["duration"] <= 0:
            continue
        cap = cv2.VideoCapture(str(path))
        previous = None
        last_cut = 0.0
        cut_times = []
        frame_index = 0
        fps = meta["fps"] or 24.0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if frame_index % max(1, int(fps / 4)) == 0:
                small = cv2.cvtColor(cv2.resize(frame, (96, 54)), cv2.COLOR_BGR2HSV)
                hist = cv2.calcHist([small], [0, 1], None, [24, 16], [0, 180, 0, 256])
                cv2.normalize(hist, hist)
                if previous is not None and cv2.compareHist(previous, hist, cv2.HISTCMP_BHATTACHARYYA) > 0.48:
                    stamp = frame_index / fps
                    if stamp - last_cut > 0.35:
                        cut_times.append(stamp)
                        last_cut = stamp
                previous = hist
            frame_index += 1
        cap.release()
        durations.append(meta["duration"])
        cuts.append(len(cut_times) / max(meta["duration"], 1.0))
        motion = _motion_profile(path)
        motions.append(motion["motion_magnitude"])
        zooms.append(motion["zoom_change"])
        energies.append(_audio_energy(path))
        regions.append(_caption_region(path))
    if not durations:
        raise RuntimeError("Reference videos could not be analyzed.")
    pace = 1.0 / max(float(np.mean(cuts)) if np.mean(cuts) > 0 else 0.12, 0.03)
    result = {
        "version": 1,
        "references": [p.name for p in files],
        "reference_count": len(files),
        "average_reference_duration": round(float(np.mean(durations)), 2),
        "estimated_cut_interval_seconds": round(max(1.0, min(8.0, pace)), 2),
        "cuts_per_minute": round(float(np.mean(cuts)) * 60, 2),
        "motion_profile": {
            "magnitude": round(float(np.mean(motions)), 4),
            "zoom_change": round(float(np.mean(zooms)), 4),
        },
        "caption_placement": max(set(regions), key=regions.count) if regions else "lower_third",
        "audio_energy": {
            "rms_mean": round(float(np.mean([e["rms_mean"] for e in energies])), 5),
            "rms_peak": round(float(np.mean([e["rms_peak"] for e in energies])), 5),
        },
        "analysis_note": "Computer-vision estimates; caption placement is heuristic and can be edited.",
    }
    target = output or STYLE / "style_sheet.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    try:
        from PIL import features
        layout = ImageFont.Layout.RAQM if features.check_feature("raqm") else ImageFont.Layout.BASIC
    except Exception:
        layout = ImageFont.Layout.BASIC
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size, layout_engine=layout)
    return ImageFont.load_default()


def _phrases(script: str, duration: float) -> list[dict[str, Any]]:
    chunks = [x.strip() for x in re.split(r"(?<=[.!?।])\s+|[\n]+", script) if x.strip()]
    if not chunks:
        chunks = [script.strip()]
    weights = [max(1, len(re.findall(r"\S+", x))) for x in chunks]
    total = sum(weights)
    cursor = 0.0
    out = []
    for chunk, weight in zip(chunks, weights):
        span = duration * weight / total
        out.append({"start": cursor, "end": min(duration, cursor + span), "text": chunk})
        cursor += span
    return out


def _timed_phrases(script: str, audio_path: Path, duration: float, language: str) -> list[dict[str, Any]]:
    """Prefer real word timestamps from local CPU Whisper; retain a deterministic fallback."""
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(
            str(audio_path), language={"mr": "mr", "hi": "hi", "en": "en"}.get(language, "mr"),
            word_timestamps=True, vad_filter=True, beam_size=1
        )
        words = []
        for segment in segments:
            for word in (segment.words or []):
                token = str(word.word or "")
                if token.strip():
                    words.append({"start": max(0.0, float(word.start)),
                                  "end": min(duration, float(word.end)), "text": token})
        if words:
            phrases, group = [], []
            for word in words:
                group.append(word)
                if len(group) >= 5 or re.search(r"[.!?।,]$", word["text"]):
                    phrases.append({"start": group[0]["start"], "end": group[-1]["end"],
                                    "text": "".join(w["text"] for w in group).strip()})
                    group = []
            if group:
                phrases.append({"start": group[0]["start"], "end": group[-1]["end"],
                                "text": "".join(w["text"] for w in group).strip()})
            return [p for p in phrases if p["text"] and p["end"] > p["start"]]
    except Exception as error:
        print("Whisper timing unavailable; using subtitle timing fallback:", str(error)[:160], file=sys.stderr)
    return _phrases(script, duration)


def _edge_tts(text: str, language: str, output: Path) -> bool:
    try:
        import edge_tts
        voices = LANG_VOICES.get(language, LANG_VOICES["mr"])
        voice = voices[0]
        async def save() -> None:
            communicate = edge_tts.Communicate(text=text, voice=voice, rate="+0%")
            await communicate.save(str(output))
        asyncio.run(save())
        return output.exists() and output.stat().st_size > 1000
    except Exception:
        output.unlink(missing_ok=True)
        return False


def _fallback_tts(text: str, language: str, output: Path) -> None:
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        raise RuntimeError("Free TTS unavailable: Edge TTS failed and eSpeak is not installed.")
    voice = {"mr": "hi", "hi": "hi", "en": "en-in"}.get(language, "hi")
    subprocess.run([exe, "-v", voice, "-s", "145", "-w", str(output), text],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _caption_frame(frame: np.ndarray, text: str, placement: str, mark: str | None) -> np.ndarray:
    # No caption should mean no empty translucent caption panel.
    if not text and not mark:
        return frame
    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).convert("RGBA")
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    if text:
        font = _font(62)
        # Wrap into at most two centered lines, preserving Devanagari grapheme clusters.
        words = text.split()
        lines, current = [], ""
        for word in words:
            candidate = (current + " " + word).strip()
            if draw.textbbox((0, 0), candidate, font=font)[2] > WIDTH - 100 and current:
                lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            lines.append(current)
        lines = lines[-2:]
        heights = [draw.textbbox((0, 0), line, font=font)[3] for line in lines]
        block_h = sum(heights) + max(0, len(lines) - 1) * 12 + 42
        y = 1350 if placement == "lower_third" else (260 if placement == "upper" else 850)
        if y + block_h > HEIGHT - 80:
            y = HEIGHT - block_h - 110
        draw.rounded_rectangle((36, y - 20, WIDTH - 36, y + block_h),
                               radius=28, fill=(0, 0, 0, 178), outline=(210, 25, 35, 220), width=3)
        yy = y
        for line, h in zip(lines, heights):
            box = draw.textbbox((0, 0), line, font=font, stroke_width=2)
            x = (WIDTH - (box[2] - box[0])) // 2
            draw.text((x, yy), line, font=font, fill=(255, 255, 255, 255),
                      stroke_width=2, stroke_fill=(0, 0, 0, 255))
            yy += h + 12
    if mark:
        mf = _font(30)
        label = mark[:42]
        box = draw.textbbox((0, 0), label, font=mf)
        draw.text(((WIDTH - (box[2] - box[0])) // 2, HEIGHT - 72), label,
                  font=mf, fill=(235, 235, 235, 205), stroke_width=1, stroke_fill=(0, 0, 0, 180))
    merged = Image.alpha_composite(image, overlay).convert("RGB")
    return cv2.cvtColor(np.asarray(merged), cv2.COLOR_RGB2BGR)


def _fit_zoom(frame: np.ndarray, t: float, zoom_strength: float) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = max(WIDTH / max(w, 1), HEIGHT / max(h, 1))
    base_w, base_h = int(w * scale), int(h * scale)
    resized = cv2.resize(frame, (base_w, base_h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    extra = min(0.10, max(0.025, zoom_strength * 0.10))
    zoom = 1.0 + extra * (0.5 + 0.5 * math.sin(t * 1.7))
    crop_w, crop_h = max(1, int(WIDTH / zoom)), max(1, int(HEIGHT / zoom))
    x_max, y_max = max(0, base_w - crop_w), max(0, base_h - crop_h)
    x = int(x_max * (0.5 + 0.32 * math.sin(t * 0.55)))
    y = int(y_max * (0.5 + 0.24 * math.cos(t * 0.43)))
    crop = resized[y:y + crop_h, x:x + crop_w]
    return cv2.resize(crop, (WIDTH, HEIGHT), interpolation=cv2.INTER_LINEAR)


def _cinematic_grade(frame: np.ndarray) -> np.ndarray:
    """Subtle contrast, restrained saturation and edge vignette for a cinematic look."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1].astype(np.float32) * 0.82, 0, 255).astype(np.uint8)
    value = hsv[:, :, 2].astype(np.float32)
    hsv[:, :, 2] = np.clip((value - 118.0) * 1.08 + 112.0, 0, 255).astype(np.uint8)
    graded = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    h, w = graded.shape[:2]
    yy, xx = np.ogrid[:h, :w]
    nx = (xx - (w - 1) / 2) / max(w / 2, 1)
    ny = (yy - (h - 1) / 2) / max(h / 2, 1)
    radius = np.sqrt(nx * nx + ny * ny)
    vignette = np.clip(1.0 - 0.20 * np.maximum(0.0, radius - 0.28), 0.76, 1.0)
    return np.clip(graded.astype(np.float32) * vignette[:, :, None], 0, 255).astype(np.uint8)


def render_reel(
    script: str,
    language: str = "mr",
    raw_dir: Path = RAW,
    output_dir: Path = EXPORT,
    audio_path: Path | None = None,
    duration_seconds: int = 15,
    branding: str = "",
    style_sheet: Path | None = None,
) -> Path:
    ensure_dirs()
    clips = sorted(p for p in raw_dir.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
    if not clips:
        raise RuntimeError("No raw clips found. Upload a clip to Telegram or add videos to raw_videos/.")
    target = max(8, min(180, int(duration_seconds)))
    sheet_path = style_sheet or STYLE / "style_sheet.json"
    style = json.loads(sheet_path.read_text(encoding="utf-8")) if sheet_path.exists() else {}
    cut_interval = float(style.get("estimated_cut_interval_seconds", 3.0))
    cut_interval = max(1.5, min(7.0, cut_interval))
    placement = str(style.get("caption_placement", "lower_third"))
    zoom_strength = float(style.get("motion_profile", {}).get("zoom_change", 0.35))
    output_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "-", (script.splitlines()[0][:40] if script else "reel")).strip("-") or "reel"
    output = output_dir / f"untraced_{safe}_{target}s_{int(time.time())}.mp4"
    voice_tmp = output_dir / "voiceover.mp3"
    if audio_path and audio_path.exists():
        narration = audio_path
    else:
        if not _edge_tts(script, language, voice_tmp):
            _fallback_tts(script, language, voice_tmp)
        narration = voice_tmp
    # Audio duration is authoritative for generated voice; preserve requested length as a ceiling.
    audio_meta = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                      "-of", "default=noprint_wrappers=1:nokey=1", str(narration)])
    audio_duration = float(audio_meta.stdout.strip() or target)
    final_duration = min(float(target), max(5.0, audio_duration))
    captions = _timed_phrases(script, narration, final_duration, language)
    with tempfile.TemporaryDirectory(prefix="untraced-reel-") as temp_dir:
        silent = Path(temp_dir) / "video.mp4"
        command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                   "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", "-an",
                   "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24",
                   "-pix_fmt", "yuv420p", str(silent)]
        encoder = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        frame_count = int(final_duration * FPS)
        caps = [cv2.VideoCapture(str(p)) for p in clips]
        metas = [probe(p) for p in clips]
        valid = [(c, m) for c, m in zip(caps, metas) if m["duration"] > 0 and m["width"] > 0]
        if not valid:
            raise RuntimeError("All raw clips were unreadable.")
        for cap in caps:
            if all(cap is not valid_cap for valid_cap, _ in valid):
                cap.release()
        try:
            for frame_no in range(frame_count):
                t = frame_no / FPS
                clip_index = min(len(valid) - 1, int(t / cut_interval) % len(valid))
                cap, meta = valid[clip_index]
                local_t = (t % max(0.2, meta["duration"])) if len(valid) == 1 else ((t % cut_interval) % max(0.2, meta["duration"]))
                cap.set(cv2.CAP_PROP_POS_MSEC, local_t * 1000)
                ok, frame = cap.read()
                if not ok:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = cap.read()
                if not ok:
                    frame = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
                canvas = _cinematic_grade(_fit_zoom(frame, t, zoom_strength))
                phrase = next((c["text"] for c in captions if c["start"] <= t < c["end"]), "")
                canvas = _caption_frame(canvas, phrase, placement, branding or None)
                encoder.stdin.write(canvas.tobytes())
        finally:
            encoder.stdin.close()
            err = encoder.stderr.read().decode("utf-8", "replace")
            code = encoder.wait()
            for cap, _ in valid:
                cap.release()
            if code != 0:
                raise RuntimeError("FFmpeg video encode failed: " + err[-1200:])
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(narration),
                        "-map", "0:v:0", "-map", "1:a:0", "-t", str(final_duration),
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                        str(output)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if not output.exists() or output.stat().st_size < 100_000:
        raise RuntimeError("Rendered MP4 failed output validation.")
    return output


def drive_service():
    """Use the user's existing OAuth grant via the private Worker bridge.

    The short-lived access token is fetched per job and never persisted in GitHub.
    """
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
    token = os.environ.get("REELS_DRIVE_ACCESS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Private Drive token was not provided by the connected UNTRACED Worker.")
    creds = Credentials(token=token, scopes=["https://www.googleapis.com/auth/drive"])
    return build("drive", "v3", credentials=creds, cache_discovery=False), MediaFileUpload, MediaIoBaseDownload


def _drive_folder(service, name: str, parent: str | None) -> str:
    q = "mimeType='application/vnd.google-apps.folder' and name='" + name.replace("'", "\\'") + "' and trashed=false"
    if parent:
        q += " and '" + parent + "' in parents"
    found = service.files().list(q=q, pageSize=10, fields="files(id,name)").execute().get("files", [])
    if len(found) > 1:
        raise RuntimeError(f"Duplicate Google Drive folders named {name!r}; refusing ambiguous sync.")
    if found:
        return found[0]["id"]
    body = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent:
        body["parents"] = [parent]
    return service.files().create(body=body, fields="id").execute()["id"]


def _ensure_drive_structure(service) -> dict[str, str]:
    private_root = _drive_folder(service, "UNTRACED_PRIVATE_STORAGE", None)
    base = _drive_folder(service, "Reels_Studio", private_root)
    return {name: _drive_folder(service, name, base) for name in ("raw_videos", "style_reference", "export")}


def _download_folder(service, folder_id: str, target: Path, downloader) -> None:
    from io import FileIO
    target.mkdir(parents=True, exist_ok=True)
    page = None
    while True:
        result = service.files().list(q=f"'{folder_id}' in parents and trashed=false",
            pageSize=100, pageToken=page, fields="nextPageToken,files(id,name,mimeType)").execute()
        for item in result.get("files", []):
            if item.get("mimeType") == "application/vnd.google-apps.folder":
                _download_folder(service, item["id"], target / item["name"], downloader)
                continue
            path = target / item["name"]
            request = service.files().get_media(fileId=item["id"])
            with FileIO(str(path), "wb") as fh:
                transfer = downloader(request, fh)
                done = False
                while not done:
                    _, done = transfer.next_chunk()
        page = result.get("nextPageToken")
        if not page:
            break


def sync_from_drive() -> dict[str, str]:
    service, _, downloader = drive_service()
    folders = _ensure_drive_structure(service)
    _download_folder(service, folders["raw_videos"], RAW, downloader)
    _download_folder(service, folders["style_reference"], STYLE, downloader)
    return folders


def sync_to_drive(paths: list[Path]) -> list[str]:
    service, uploader, _ = drive_service()
    folders = _ensure_drive_structure(service)
    ids = []
    for path in paths:
        if not path.exists():
            continue
        parent = folders["export"] if path.suffix.lower() == ".mp4" else folders["style_reference"]
        escaped = path.name.replace("\\", "\\\\").replace("'", "\\'")
        query = f"'{parent}' in parents and name = '{escaped}' and trashed = false"
        matches = service.files().list(q=query, pageSize=10, fields="files(id,name)").execute().get("files", [])
        if len(matches) > 1:
            raise RuntimeError(f"Duplicate Drive file checkpoints for {path.name!r}; refusing overwrite.")
        media = uploader(str(path), resumable=True)
        if matches:
            saved = service.files().update(fileId=matches[0]["id"], media_body=media, fields="id,name").execute()
        else:
            metadata = {"name": path.name, "parents": [parent]}
            saved = service.files().create(body=metadata, media_body=media, fields="id,name").execute()
        ids.append(saved["id"])
    return ids


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("analyze", "render"), required=True)
    parser.add_argument("--language", choices=("mr", "hi", "en"), default="mr")
    parser.add_argument("--script", default="")
    parser.add_argument("--duration", type=int, default=15)
    parser.add_argument("--audio", default="")
    parser.add_argument("--branding", choices=("off", "untraced", "pratik_untraced"), default="off")
    args = parser.parse_args()
    ensure_dirs()
    folders = sync_from_drive()
    if args.mode == "analyze":
        sheet = analyze_style()
        uploaded = sync_to_drive([STYLE / "style_sheet.json"])
        print(json.dumps({"status": "success", "style_sheet": sheet, "drive_file_ids": uploaded}, ensure_ascii=False))
        return 0
    script = args.script.strip()
    if not script and not args.audio:
        raise RuntimeError("Render mode needs --script or --audio.")
    if not script and args.audio:
        script = ""  # Uploaded narration is transcribed for captions; do not speak its filename.
    audio = Path(args.audio) if args.audio else None
    brand = {"off": "", "untraced": "UNTRACED", "pratik_untraced": "PRATIK UNTRACED"}[args.branding]
    output = render_reel(script, args.language, audio_path=audio, duration_seconds=args.duration, branding=brand)
    uploaded = sync_to_drive([output])
    print(json.dumps({"status": "success", "output": str(output), "drive_file_ids": uploaded}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": str(exc)[:600]}), file=sys.stderr)
        raise SystemExit(1)
