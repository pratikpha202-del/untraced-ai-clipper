"""Reusable, provider-neutral visual profiles for every UNTRACED story.

Genre controls mood and visual treatment; geography, culture and era are separate
story facts and are never guessed from genre. All helpers are pure Python/CPU.
"""
from __future__ import annotations

from typing import Any

GENRE_PROFILES: dict[str, dict[str, str]] = {
    "mystery": {"lighting": "controlled low-key cinematic lighting, motivated practical lights, restrained suspense", "palette": "deep charcoal, muted amber and cool blue accents", "atmosphere": "subtle dust or environmental haze only when justified by the location"},
    "horror": {"lighting": "high-contrast motivated lighting, readable silhouettes, deliberate shadow", "palette": "desaturated charcoal with restrained cold or warning accents", "atmosphere": "subtle fog or airborne particles only when the scene supports them"},
    "history": {"lighting": "period-appropriate natural and practical lighting", "palette": "materials and pigments appropriate to the documented period", "atmosphere": "historically plausible environment; no fantasy embellishment unless scripted"},
    "science": {"lighting": "clear cinematic explanatory lighting", "palette": "clean neutral tones with restrained scientific accent colors", "atmosphere": "precise real-world or explicitly labeled conceptual visualization"},
    "psychology": {"lighting": "intimate controlled lighting with expressive contrast", "palette": "restrained neutral palette with intentional emotional accents", "atmosphere": "symbolic visual metaphors only when they clarify the narration"},
    "romance": {"lighting": "soft motivated natural light and gentle highlights", "palette": "warm restrained colors with natural skin tones", "atmosphere": "subtle environmental movement appropriate to the location"},
    "comedy": {"lighting": "bright readable lighting and clear staging", "palette": "lively but coherent colors", "atmosphere": "clean uncluttered compositions that support physical comedy"},
    "motivation": {"lighting": "uplifting natural or practical lighting", "palette": "clear warm tones with realistic contrast", "atmosphere": "purposeful visual progression rather than repetitive stock imagery"},
    "scifi": {"lighting": "designed cinematic lighting consistent with the stated technology and world", "palette": "coherent restrained futuristic palette", "atmosphere": "speculative technology only where the script establishes it"},
    "general": {"lighting": "cinematic motivated lighting appropriate to the described moment", "palette": "coherent natural palette", "atmosphere": "environmental detail only when supported by the script"},
}

_GENRE_ALIASES = {
    "thriller": "mystery", "unsolved mystery": "mystery", "dark psychology": "psychology",
    "facts": "science", "documentary": "history", "sci-fi": "scifi",
    "romantic": "romance", "comedy": "comedy", "horror mystery": "horror",
}


def normalize_genre(value: Any) -> str:
    key = " ".join(str(value or "general").strip().lower().replace("_", " ").split())
    key = _GENRE_ALIASES.get(key, key)
    return key if key in GENRE_PROFILES else "general"


def build_visual_context(project: dict[str, Any], scene: dict[str, Any]) -> dict[str, str]:
    """Build scene-specific art direction without inventing geography or history."""
    genre = normalize_genre(project.get("genre") or project.get("story_type") or project.get("theme"))
    profile = GENRE_PROFILES[genre]
    era = str(scene.get("era") or project.get("era") or "").strip()
    region = str(scene.get("region") or project.get("region") or "").strip()
    location = str(scene.get("location_name") or scene.get("location") or project.get("location") or "").strip()
    culture = str(scene.get("culture") or project.get("culture") or "").strip()
    architecture = str(scene.get("architecture_style") or project.get("architecture_style") or "").strip()
    environment = str(scene.get("background_description") or "").strip()
    environment_lock = str(scene.get("environment_lock") or "").strip()
    recurring_objects = scene.get("recurring_objects") or project.get("recurring_objects") or ""
    if isinstance(recurring_objects, (list, tuple)):
        recurring_objects = ", ".join(str(item).strip() for item in recurring_objects if str(item).strip())
    return {
        "genre": genre,
        "art_direction": "; ".join((profile["lighting"], profile["palette"], profile["atmosphere"])),
        "era": era,
        "region": region,
        "location": location,
        "culture": culture,
        "architecture": architecture,
        "environment": environment,
        "environment_lock": environment_lock,
        "recurring_objects": str(recurring_objects).strip(),
    }
