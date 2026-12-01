"""RQ worker entry point. Deploy as a separate background worker service."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from redis import Redis
from rq import Queue, Worker

from services.gemini_script import generate_video_script
from services.gemini_tts import generate_narration
from services.storage import upload_file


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


if __name__ == "__main__":
    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        raise RuntimeError("REDIS_URL is required for the worker.")
    connection = Redis.from_url(redis_url)
    queue = Queue("untraced", connection=connection)
    Worker([queue], connection=connection).work()
