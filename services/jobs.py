"""Redis/RQ job queue for work that should outlive a Streamlit request."""
from __future__ import annotations

import os
import uuid


def _redis_url() -> str:
    value = os.getenv("REDIS_URL")
    if not value:
        try:
            import streamlit as st
            value = st.secrets.get("REDIS_URL")
        except Exception:
            value = None
    if not value:
        raise RuntimeError("Configure REDIS_URL to enable background jobs.")
    return str(value)


def enqueue_topic_job(topic: str, language: str, target_minutes: int,
                      voice: str, voice_style: str) -> str:
    try:
        from redis import Redis
        from rq import Queue
    except ImportError as exc:
        raise RuntimeError("Install redis and rq to enable background jobs.") from exc
    if not topic.strip():
        raise ValueError("Enter a topic before queueing a job.")
    connection = Redis.from_url(_redis_url())
    queue = Queue("untraced", connection=connection, default_timeout=3600)
    job_id = uuid.uuid4().hex
    queue.enqueue(
        "worker.generate_script_and_voice",
        topic=topic,
        language=language,
        target_minutes=target_minutes,
        voice=voice,
        voice_style=voice_style,
        project_job_id=job_id,
        job_id=job_id,
        job_timeout=3600,
        result_ttl=86400,
        failure_ttl=604800,
    )
    return job_id


def get_job_status(job_id: str) -> dict:
    from redis import Redis
    from rq.job import Job
    job = Job.fetch(job_id, connection=Redis.from_url(_redis_url()))
    return {
        "id": job.id,
        "status": job.get_status(refresh=True),
        "result": job.result,
        "error": job.exc_info if job.is_failed else None,
    }


def enqueue_render_job(project_id: str, image_keys: list[str], audio_key: str,
                       music_key: str | None = None, shorts_count: int = 2,
                       shorts_seconds: int = 40) -> str:
    try:
        from redis import Redis
        from rq import Queue
    except ImportError as exc:
        raise RuntimeError("Install redis and rq to enable background jobs.") from exc
    if not image_keys or not audio_key:
        raise ValueError("Upload Flow images and generate narration before queueing render.")
    connection = Redis.from_url(_redis_url())
    queue = Queue("untraced", connection=connection, default_timeout=7200)
    job_id = uuid.uuid4().hex
    queue.enqueue(
        "worker.render_project",
        project_id=project_id,
        image_keys=image_keys,
        audio_key=audio_key,
        music_key=music_key,
        shorts_count=shorts_count,
        shorts_seconds=shorts_seconds,
        job_id=job_id,
        job_timeout=7200,
        result_ttl=86400,
        failure_ttl=604800,
    )
    return job_id
