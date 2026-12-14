"""News-only job entrypoint: fetch licensed media, create Marathi voice/subtitles, render and Telegram-preview."""
from __future__ import annotations
import json, math, os, re, subprocess, sys, urllib.parse, wave
from pathlib import Path
import requests
import edge_tts
from news_renderer import render_news_video
from PIL import Image

ROOT = Path("news-work")
ROOT.mkdir(exist_ok=True)

def fail(message: str) -> None:
    print("NEWS_RENDER_ERROR: " + message, file=sys.stderr)
    raise SystemExit(2)

def download(url: str, target: Path, limit: int = 45 * 1024 * 1024) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        fail("Every media URL must use HTTPS.")
    with requests.get(url, stream=True, timeout=45) as response:
        response.raise_for_status()
        total = 0
        with target.open("wb") as handle:
            for chunk in response.iter_content(1024 * 256):
                if not chunk:
                    continue
                total += len(chunk)
                if total > limit:
                    fail("A downloaded News asset exceeded the 45 MB limit.")
                handle.write(chunk)
    if not target.exists() or target.stat().st_size < 128:
        fail("A News asset download was empty.")

def stamp(seconds: float) -> str:
    ms = max(0, int(seconds * 1000))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def build_avatar_animation(sheet_path: Path, audio_path: Path, output_dir: Path) -> Path:
    """Split the 2x2 avatar sheet and drive only its mouth/blink poses from narration RMS."""
    with Image.open(sheet_path) as source:
        if source.mode not in ("RGBA", "LA") or source.getchannel("A").getextrema()[0] == 255:
            fail("Presenter sprite sheet must have a real transparent alpha channel.")
        sheet = source.convert("RGBA")
    width, height = sheet.size
    if width < 400 or height < 400:
        fail("The 2D presenter sprite sheet is too small.")
    boxes = [(0, 0, width // 2, height // 2),
             (width // 2, 0, width, height // 2),
             (0, height // 2, width // 2, height),
             (width // 2, height // 2, width, height)]
    poses = [sheet.crop(box) for box in boxes]
    canvas_w, canvas_h = max(p.width for p in poses), max(p.height for p in poses)
    normalized = []
    for pose in poses:
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        canvas.alpha_composite(pose, ((canvas_w-pose.width)//2, (canvas_h-pose.height)//2))
        normalized.append(canvas)
    pcm = ROOT / "narration_lipsync.wav"
    subprocess.run(["ffmpeg","-hide_banner","-y","-i",str(audio_path),"-ac","1","-ar","16000","-f","wav",str(pcm)],
                   check=True, capture_output=True, text=True)
    with wave.open(str(pcm), "rb") as wav:
        rate = wav.getframerate()
        raw = wav.readframes(wav.getnframes())
    import array
    samples = array.array("h")
    samples.frombytes(raw)
    if not samples:
        fail("Could not read narration samples for presenter lip-sync.")
    fps, window = 30, max(1, rate // 30)
    rms_values = []
    for start in range(0, len(samples), window):
        chunk = samples[start:start+window]
        rms_values.append(math.sqrt(sum(int(v)*int(v) for v in chunk)/len(chunk))/32768.0 if chunk else 0.0)
    ordered = sorted(rms_values)
    threshold = max(0.012, ordered[len(ordered)//2] * 0.72)
    output_dir.mkdir(parents=True, exist_ok=True)
    for frame, rms in enumerate(rms_values):
        pose = normalized[2] if rms >= threshold*1.65 else normalized[1] if rms >= threshold*0.82 else normalized[0]
        if frame % (fps*3+17) in (0,1) and pose is normalized[0]:
            pose = normalized[3]
        pose.save(output_dir / f"frame{frame+1:05d}.png")
    return output_dir

def build_news_description(topic: str, script: str, sources: list[dict]) -> str:
    """Create a copy-ready video description with the exact source/post credits."""
    clean_topic = re.sub(r"\s+", " ", str(topic or "UNTRACED News")).strip()
    clean_script = re.sub(r"\s+", " ", str(script or "")).strip()
    lines = [clean_topic, "", clean_script[:700], "", "Sources & image credits:"]
    for index, source in enumerate(sources, 1):
        credit = re.sub(r"[\r\n]+", " ", str(source.get("credit") or "Source credit unavailable")).strip()
        post_url = str(source.get("post_url") or source.get("source_url") or "").strip()
        title = re.sub(r"[\r\n]+", " ", str(source.get("title") or "")).strip()
        if post_url.startswith("https://") and credit:
            lines.append(f"{index}. {credit}" + (f" — {title}" if title else ""))
            lines.append(post_url)
    lines.extend(["", "Video: UNTRACED News", "Source links are provided for attribution and verification."])
    return "\n".join(lines).strip() + "\n"


def main() -> None:
    if len(sys.argv) != 2:
        fail("Payload file argument missing.")
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    script = str(data.get("script") or "").strip()
    sources = data.get("sources") or []
    presenter_url = str(data.get("presenter_url") or "").strip()
    if not script:
        fail("Approved Marathi narration script is missing.")
    if not sources:
        fail("No verified real News footage/photo sources were attached. Add a JSON source manifest with HTTPS URLs and rights (licensed, public_domain, owned, or written_permission).")
    local_sources = []
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            fail(f"Source {index + 1} manifest entry is invalid.")
        url = str(source.get("url") or source.get("source_url") or "").strip()
        rights = str(source.get("rights") or "").strip().lower()
        editorial_basis = str(source.get("editorial_basis") or "").strip()
        credit = str(source.get("credit") or "").strip()
        post_url = str(source.get("post_url") or "").strip()
        if rights == "editorial_reporting":
            if editorial_basis != "india_current_events_reporting_review_required" or not credit or not post_url.startswith("https://"):
                fail(f"Source {index + 1} needs an explicit editorial-reporting basis, visible credit, and original X/post URL.")
        elif rights not in {"licensed", "public_domain", "owned", "written_permission"}:
            fail(f"Source {index + 1} has no explicit reuse rights or declared editorial-reporting basis.")
        suffix = Path(urllib.parse.urlparse(url).path).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".m4v", ".webm", ".mkv"}:
            suffix = ".mp4" if str(source.get("media_type", "")).lower() == "video" else ".jpg"
        target = ROOT / f"source_{index+1}{suffix}"
        download(url, target)
        local_sources.append({"path": str(target), "source_url": url, "rights": rights,
                              "credit": credit, "post_url": post_url,
                              "editorial_basis": editorial_basis})
    presenter_frames = None
    if presenter_url:
        presenter = ROOT / "presenter_sprite_sheet.png"
        download(presenter_url, presenter)
        if presenter.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
            fail("Presenter sprite sheet must be a PNG with transparent background.")
    audio = ROOT / "narration.mp3"
    voice = "mr-IN-AarohiNeural" if str(data.get("language", "Marathi")).lower().startswith("mar") else "hi-IN-SwaraNeural"
    import asyncio
    asyncio.run(edge_tts.Communicate(script, voice).save(str(audio)))
    duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio)], text=True).strip())
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", script) if s.strip()]
    if not sentences:
        sentences = [script]
    weights = [max(1, len(s.split())) for s in sentences]
    total = sum(weights); cursor = 0.0; blocks = []
    for i, (sentence, weight) in enumerate(zip(sentences, weights), 1):
        end = duration if i == len(sentences) else cursor + duration * weight / total
        blocks.append(f"{i}\n{stamp(cursor)} --> {stamp(end)}\n{sentence}\n")
        cursor = end
    subtitles = ROOT / "captions.srt"
    subtitles.write_text("\n".join(blocks), encoding="utf-8")
    if presenter_url:
        presenter_frames = build_avatar_animation(presenter, audio, ROOT / "presenter_frames")
    credit_blocks = []
    credit_cursor = 0.0
    segment_duration = duration / len(local_sources)
    for index, item in enumerate(local_sources, 1):
        credit = str(item.get("credit") or "Source credit unavailable").replace("\n", " ").strip()
        post_url = str(item.get("post_url") or item.get("source_url") or "").replace("\n", " ").strip()
        end = duration if index == len(local_sources) else credit_cursor + segment_duration
        credit_blocks.append(f"{index}\n{stamp(credit_cursor)} --> {stamp(end)}\nSource: {credit} | {post_url}\n")
        credit_cursor = end
    source_credits = ROOT / "source_credits.srt"
    source_credits.write_text("\n".join(credit_blocks), encoding="utf-8")
    description = ROOT / "UNTRACED_NEWS_DESCRIPTION.txt"
    description.write_text(build_news_description(str(data.get("topic", "")), script, local_sources), encoding="utf-8")
    output = ROOT / "UNTRACED_NEWS_9x16.mp4"
    result = render_news_video(local_sources, audio, subtitles, output, aspect="9:16",
                               presenter_frames_dir=presenter_frames,
                               source_credit_path=source_credits)
    # Save the finished MP4 into the owner's private Google Drive before Telegram delivery.
    runner_base = str(os.environ.get("NEWS_UPLOAD_WORKER_URL") or "https://untraced-telegram-control.pratikpha202.workers.dev").rstrip("/")
    oauth_secret = str(os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", ""))
    if not oauth_secret:
        fail("Private Drive upload is not configured because the Google OAuth client secret is unavailable.")
    import hashlib
    upload_token = hashlib.sha256(("UNTRACED_RENDER_UPLOAD_V2:" + oauth_secret).encode("utf-8")).hexdigest()
    with output.open("rb") as handle:
        upload_response = requests.post(
            runner_base + "/news/asset-upload",
            headers={"Authorization": "Bearer " + upload_token},
            data={"project_id": str(data["project_id"]), "user_id": str(data["user_id"])},
            files={
                "video": ("UNTRACED_NEWS.mp4", handle, "video/mp4"),
                "description": ("UNTRACED_NEWS_DESCRIPTION.txt", description.open("rb"), "text/plain; charset=utf-8"),
            },
            timeout=240,
        )
    upload_response.raise_for_status()
    drive_result = upload_response.json()
    if not drive_result.get("ok") or not drive_result.get("drive_file_id"):
        fail("Private Google Drive upload did not return a verified file ID.")
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = str(data["chat_id"])
    with output.open("rb") as video:
        response = requests.post(f"https://api.telegram.org/bot{token}/sendVideo",
            data={"chat_id": chat_id, "caption": f"UNTRACED NEWS | {data.get('topic','')}"[:900]},
            files={"video": ("UNTRACED_NEWS.mp4", video, "video/mp4")}, timeout=180)
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        fail("Telegram preview delivery failed: " + str(body.get("description", "unknown error")))
    print(json.dumps({"ok": True, "project_id": data.get("project_id"), "renderer": result["renderer"], "duration_seconds": result["duration_seconds"], "telegram_preview": True, "drive_saved": True, "drive_file_id": drive_result["drive_file_id"], "drive_file_name": drive_result["drive_file_name"], "description_file_id": drive_result.get("description_file_id"), "description_file_name": drive_result.get("description_file_name"), "source_credits_burned_in": True, "presenter_lip_sync": bool(presenter_frames)}))
if __name__ == "__main__":
    main()
