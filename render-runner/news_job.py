"""News-only job entrypoint: fetch approved media, create Marathi voice, render and Telegram-preview."""
from __future__ import annotations
import json, math, os, re, subprocess, sys, urllib.parse, wave
from pathlib import Path
import requests
import edge_tts
from news_renderer import render_news_video, build_news_description
from PIL import Image, ImageDraw, ImageFont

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

def create_original_news_graphics(topic: str, script: str) -> list[dict]:
    """Create original cricket-stadium illustrations instead of black text-only cards."""
    cards_dir = ROOT / "original_graphics"
    cards_dir.mkdir(parents=True, exist_ok=True)
    width, height = 1080, 1920
    font_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    ]
    font_path = next((p for p in font_candidates if Path(p).is_file()), None)
    made = []
    for index in range(1, 9):
        image = Image.new("RGB", (width, height))
        pixels = image.load()
        for y in range(height):
            t = y / max(1, height - 1)
            color = (int(7 + 5*t), int(15 + 25*t), int(32 + 17*t))
            for x in range(width):
                pixels[x, y] = color
        draw = ImageDraw.Draw(image)
        draw.ellipse((-240, 420, 1320, 1640), fill=(19, 47, 53), outline=(75, 105, 98), width=18)
        draw.arc((-160, 470, 1240, 1320), 185, 355, fill=(180, 145, 82), width=12)
        for row in range(5):
            yy = 610 + row*92
            for col in range(22):
                xx = 35 + col*49 + (row % 2)*20
                radius = 4 + ((row+col+index) % 3)
                shade = (130 + (col*7)%90, 110 + (row*13)%100, 75 + (col*5)%80)
                draw.ellipse((xx-radius, yy-radius, xx+radius, yy+radius), fill=shade)
        for cx in (105, 975):
            draw.ellipse((cx-110, 190, cx+110, 410), fill=(34, 57, 77))
            draw.ellipse((cx-70, 230, cx+70, 370), fill=(90, 111, 130))
            for lamp in range(4):
                lx = cx-27 + lamp*18
                draw.ellipse((lx-7, 285, lx+7, 315), fill=(255, 239, 183))
        draw.ellipse((-100, 900, 1180, 2050), fill=(34, 105, 74), outline=(145, 160, 112), width=10)
        draw.polygon([(400, 1100), (680, 1100), (850, 1920), (230, 1920)], fill=(174, 139, 91))
        draw.line((540, 1120, 540, 1900), fill=(230, 210, 166), width=5)
        draw.line((450, 1460, 630, 1460), fill=(245, 235, 210), width=8)
        for sx in (510, 540, 570):
            draw.line((sx, 1400, sx, 1460), fill=(245, 235, 210), width=10)
        shift = (index % 3) * 28
        draw.ellipse((690+shift, 1080, 790+shift, 1180), fill=(12, 18, 26))
        draw.line((735+shift, 1170, 700+shift, 1430), fill=(12, 18, 26), width=48)
        draw.line((720+shift, 1230, 600+shift, 1320), fill=(12, 18, 26), width=30)
        draw.line((735+shift, 1240, 830+shift, 1150), fill=(12, 18, 26), width=28)
        draw.line((830+shift, 1150, 900+shift, 930), fill=(193, 165, 112), width=20)
        draw.line((700+shift, 1420, 640+shift, 1660), fill=(12, 18, 26), width=35)
        draw.line((710+shift, 1420, 820+shift, 1640), fill=(12, 18, 26), width=35)
        bx, by = 250 + (index*83)%500, 820 + (index*47)%250
        draw.line((bx-150, by+100, bx, by), fill=(236, 192, 105), width=8)
        draw.ellipse((bx-18, by-18, bx+18, by+18), fill=(235, 72, 62))
        if font_path and index == 1:
            title_font = ImageFont.truetype(font_path, 50)
            draw.rounded_rectangle((60, 90, 1020, 290), radius=34, fill=(5, 12, 24), outline=(220, 170, 78), width=5)
            draw.text((95, 125), "INDIA'S RECORD CHASE", font=title_font, fill=(255, 226, 160))
        path = cards_dir / f"original_cricket_visual_{index:02d}.png"
        image.save(path, "PNG", optimize=True)
        made.append({"path": str(path), "rights": "owned", "credit": "UNTRACED original cricket illustration"})
    return made

def main() -> None:
    if len(sys.argv) != 2:
        fail("Payload file argument missing.")
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    script = str(data.get("script") or "").strip()
    sources = data.get("sources") or []
    presenter_url = str(data.get("presenter_url") or "").strip()
    if not script:
        fail("Approved Marathi narration script is missing.")
    local_sources = []
    if not sources:
        print("No external media supplied; generating original graphics only (no broadcast footage or X media).")
        local_sources = create_original_news_graphics(str(data.get("topic", "")), script)
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            fail(f"Source {index + 1} manifest entry is invalid.")
        url = str(source.get("url") or source.get("source_url") or "").strip()
        rights = str(source.get("rights") or "").strip().lower()
        if rights == "owned" and not url and source.get("path"):
            continue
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
    if presenter_url:
        presenter_frames = build_avatar_animation(presenter, audio, ROOT / "presenter_frames")
    description = ROOT / "UNTRACED_NEWS_DESCRIPTION.txt"
    description.write_text(build_news_description(str(data.get("topic", "")), script, local_sources), encoding="utf-8")
    output = ROOT / "UNTRACED_NEWS_9x16.mp4"
    # A compact, original scorecard graphic replaces subtitle text overlays.
    score_font_path = next((p for p in [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ] if Path(p).is_file()), None)
    if not score_font_path:
        fail("A font for the cricket scorecard is unavailable.")
    scorecard = ROOT / "cricket_scorecard.png"
    score_img = Image.new("RGBA", (900, 240), (8, 15, 28, 238))
    score_draw = ImageDraw.Draw(score_img)
    score_draw.rounded_rectangle((4, 4, 896, 236), radius=28, fill=(8, 15, 28, 238),
                                 outline=(224, 174, 74, 255), width=5)
    score_draw.text((34, 20), "SRI LANKA  340", font=ImageFont.truetype(score_font_path, 30),
                    fill=(236, 196, 105, 255))
    score_draw.text((34, 78), "INDIA  345/4", font=ImageFont.truetype(score_font_path, 58),
                    fill=(255, 255, 255, 255))
    score_draw.text((610, 95), "TARGET 341", font=ImageFont.truetype(score_font_path, 26),
                    fill=(220, 230, 240, 255))
    score_img.save(scorecard, "PNG")
    music_path = None
    music_url = str(data.get("background_music_url") or "").strip()
    if music_url:
        music_path = ROOT / "background_music"
        music_suffix = Path(urllib.parse.urlparse(music_url).path).suffix.lower()
        if music_suffix not in {".mp3", ".wav", ".m4a", ".aac", ".ogg"}:
            music_suffix = ".mp3"
        music_path = music_path.with_suffix(music_suffix)
        download(music_url, music_path, limit=20 * 1024 * 1024)
    crowd_path = None
    crowd_url = str(data.get("stadium_crowd_url") or "").strip()
    if crowd_url:
        crowd_suffix = Path(urllib.parse.urlparse(crowd_url).path).suffix.lower()
        if crowd_suffix not in {".mp3", ".wav", ".m4a", ".aac", ".ogg"}:
            crowd_suffix = ".mp3"
        crowd_path = ROOT / ("stadium_crowd" + crowd_suffix)
        download(crowd_url, crowd_path, limit=20 * 1024 * 1024)
    result = render_news_video(local_sources, audio, None, output, aspect="9:16",
                               presenter_frames_dir=presenter_frames,
                               scorecard_path=scorecard,
                               background_music_path=music_path,
                               crowd_audio_path=crowd_path)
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
            data={
                "chat_id": chat_id,
                "caption": f"UNTRACED NEWS | {data.get('topic','')}"[:900],
                "reply_markup": json.dumps({
                    "inline_keyboard": [[
                        {"text": "✅ APPROVE", "callback_data": "news_video_approve:" + str(data["project_id"])},
                        {"text": "❌ REJECT / CANCEL", "callback_data": "news_video_reject:" + str(data["project_id"])},
                    ], [
                        {"text": "🔁 REGENERATE", "callback_data": "news_video_regenerate:" + str(data["project_id"])}
                    ]]
                })
            },
            files={"video": ("UNTRACED_NEWS.mp4", video, "video/mp4")}, timeout=180)
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        fail("Telegram preview delivery failed: " + str(body.get("description", "unknown error")))
    print(json.dumps({"ok": True, "project_id": data.get("project_id"), "renderer": result["renderer"], "duration_seconds": result["duration_seconds"], "telegram_preview": True, "drive_saved": True, "drive_file_id": drive_result["drive_file_id"], "drive_file_name": drive_result["drive_file_name"], "description_file_id": drive_result.get("description_file_id"), "description_file_name": drive_result.get("description_file_name"), "source_credits_burned_in": False, "presenter_lip_sync": bool(presenter_frames)}))
if __name__ == "__main__":
    main()
