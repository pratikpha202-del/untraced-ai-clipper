"""Generate YouTube and Instagram publishing copy with Gemini."""
from __future__ import annotations

import os


def generate_metadata(topic: str, script: str, platform: str = "YouTube") -> str:
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        try:
            import streamlit as st
            api_key = st.secrets.get("GOOGLE_API_KEY") or st.secrets.get("GEMINI_API_KEY")
        except Exception:
            api_key = None
    if not api_key:
        raise RuntimeError("Set GOOGLE_API_KEY in Streamlit Cloud Secrets.")
    from google import genai
    from google.genai import types

    prompt = f"""
Create a ready-to-publish metadata pack for {platform}.
Topic: {topic}
Script context: {script[:12000]}

Return:
1. Five clickable but honest title options (no misleading clickbait).
2. One SEO-friendly description with a strong first two lines.
3. Relevant hashtags (not excessive).
4. A concise thumbnail concept and an image-generation prompt for a 16:9
   cinematic 2D illustration. Do not include text in the generated image.
5. A pinned comment that encourages genuine discussion.

Do not invent facts or claim events that are not in the script.
"""
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=os.getenv("GEMINI_TEXT_MODEL", "gemini-3.8-flash"),
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.6, max_output_tokens=3000),
    )
    result = (response.text or "").strip()
    if not result:
        raise RuntimeError("Gemini returned empty publishing metadata.")
    return result
