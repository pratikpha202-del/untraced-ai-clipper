"""RQ worker entry point. Deploy as a separate background worker service."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from redis import Redis
from rq import Queue, Worker

from services.gemini_script import generate_video_script
from services.gemini_tts import generate_narration
from services.storage import upload_file, download_file
from services.video_renderer import render_slideshow
from services.subtitles import create_srt
from services.highlights import select_highlight_starts
from services.shorts import create_vertical_shorts


def generate_script_and_voice(topic: str, language: str, target_minutes: int,
                              voice: str, voice_style: str, project_job_id: str) -> dict:
    """Generate script + voice in worker and persist artifacts to object storage."""
    with tempfile.TemporaryDirectory(prefix="untraced_job_") as temp:
        script_path = Path(temp) / "narration.txt"
        audio_path = Path(temp) / "narration.wav"
        script = generate_video_script(
            topic, language=language, target_minutes=target_minutes
        )
        script_path.write_text(script, encoding="utf-8")
        generate_narration(
            script, str(audio_path), voice=voice, style=voice_style
        )
        prefix = f"projects/{project_job_id}"
        script_key = upload_file(str(script_path), f"{prefix}/narration.txt")
        audio_key = upload_file(str(audio_path), f"{prefix}/narration.wav")
        return {
            "job_id": project_job_id,
            "script_key": script_key,
            "audio_key": audio_key,
            "word_count": len(script.split()),
            "status": "artifacts_uploaded",
        }




def render_project(project_id: str, image_keys: list[str], audio_key: str,
                   music_key: str | None = None, shorts_count: int = 2,
                   shorts_seconds: int = 40) -> dict:
    """Render long-form and vertical exports in the worker, then persist to R2."""
    if not image_keys:
        raise ValueError("At least one Flow image key is required.")
    with tempfile.TemporaryDirectory(prefix="untraced_render_job_") as temp:
        root = Path(temp)
        image_dir = root / "flow_images"
        image_dir.mkdir()
        image_paths = []
        for index, key in enumerate(image_keys, start=1):
            suffix = Path(key).suffix or ".png"
            image_path = image_dir / f"scene_{index:03d}{suffix}"
            download_file(key, str(image_path))
            image_paths.append(str(image_path))

        audio_path = str(root / "narration.wav")
        download_file(audio_key, audio_path)
        subtitle_path = str(root / "captions.srt")
        create_srt(audio_path, subtitle_path)

        music_path = None
        if music_key:
            music_path = str(root / ("background_music" + (Path(music_key).suffix or ".mp3")))
            download_file(music_key, music_path)

        video_path = str(root / "youtube_long_form.mp4")
        render_slideshow(
            image_paths, audio_path, video_path, aspect="16:9",
            background_music_path=music_path, subtitle_path=subtitle_path,
        )
        prefix = f"projects/{project_id}"
        video_key = upload_file(video_path, f"{prefix}/video/youtube_long_form.mp4")
        subtitle_key = upload_file(subtitle_path, f"{prefix}/exports/captions.srt")

        starts = select_highlight_starts(
            video_path, count=shorts_count, clip_seconds=shorts_seconds
        )
        shorts_dir = root / "shorts"
        short_paths = create_vertical_shorts(
            video_path, str(shorts_dir), count=shorts_count,
            clip_seconds=shorts_seconds, subtitle_path=subtitle_path,
            start_times=starts,
        )
        short_keys = [
            upload_file(path, f"{prefix}/exports/vertical/{Path(path).name}")
            for path in short_paths
        ]
        return {
            "project_id": project_id,
            "video_key": video_key,
            "subtitle_key": subtitle_key,
            "short_keys": short_keys,
            "status": "rendered_and_uploaded",
        }


if __name__ == "__main__":
    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        raise RuntimeError("REDIS_URL is required for the worker.")
    connection = Redis.from_url(redis_url)
    queue = Queue("untraced", connection=connection)
    Worker([queue], connection=connection).work()
