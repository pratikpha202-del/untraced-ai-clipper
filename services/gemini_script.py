"""Topic-to-script generation using the Gemini Developer API."""
from __future__ import annotations

import os


DEFAULT_TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-3.8-flash")


def generate_video_script(
    topic: str,
    language: str = "English",
    target_minutes: int = 8,
    style: str = "engaging documentary",
    research_context: str | None = None,
) -> str:
    topic = topic.strip()
    if not topic:
        raise ValueError("Enter a topic before generating a script.")
    if not 7 <= target_minutes <= 10:
        raise ValueError("Long-form target must be between 7 and 10 minutes.")
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        try:
            import streamlit as st
            api_key = st.secrets.get("GOOGLE_API_KEY") or st.secrets.get("GEMINI_API_KEY")
        except Exception:
            api_key = None
    if not api_key:
        raise RuntimeError("Set GOOGLE_API_KEY in Streamlit Cloud Secrets.")
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError("Install google-genai to generate scripts.") from exc

    words = target_minutes * 135
    evidence_block = (
        "\n\nResearch evidence (use only as factual grounding; do not invent details):\n"
        + research_context.strip()
        if research_context and research_context.strip()
        else ""
    )
    prompt = f"""
Write a complete, original YouTube narration script about: {topic}
Language: {language}. Style: {style}.
Target duration: {target_minutes} minutes, approximately {words} spoken words.
Use the research evidence appended below as the factual source of truth. Do not
invent statistics, dates, quotes, causes, or claims absent from that evidence.
Clearly distinguish confirmed facts from uncertainty and avoid presenting a
single-source trend as proof of broad popularity.
Output ONLY the narration, with a compelling opening hook, clear story progression,
natural transitions, useful factual context, and a satisfying ending with a subtle
subscribe call-to-action. Do not include camera directions, markdown tables,
timestamps, unsupported statistics, invented quotations, or claims presented as
facts without qualification. Keep it natural to speak aloud. Use paragraph breaks
between scenes. Avoid repetitive filler. Aim for the requested length.
""" + evidence_block
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=DEFAULT_TEXT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.65,
            max_output_tokens=12000,
        ),
    )
    result = (response.text or "").strip()
    if len(result.split()) < 500:
        raise RuntimeError("Gemini returned a short script. Try again or reduce the target length.")
    return result
