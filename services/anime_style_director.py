"""Mood-aware six-preset anime style director for reusable scene prompting.

This module is prompt orchestration only: it does not call a paid model or claim
that prompts alone create animation. Flow receives image prompts; motion prompts
are handed to the configured free/local animation backend.
"""
from __future__ import annotations

import re
from typing import Any

STYLE_PRESETS: dict[str, dict[str, str]] = {
    "modern_cinematic": {
        "label": "Modern Cinematic",
        "image": "high-detail 2D modern anime, clean expressive line art, vibrant cinematic colour, realistic dramatic sky, luminous clouds, rich cel shading, subtle lens flare, detailed environment, polished anime keyframe",
        "motion": "natural character acting, subtle hair and clothing secondary motion, drifting clouds, motivated environmental movement, smooth cinematic camera move, stable character design",
    },
    "retro_90s": {
        "label": "90s Retro / Vintage",
        "image": "classic 1990s hand-drawn 2D anime cel look, clean ink outlines, soft muted warm colours, restrained highlights, subtle film grain, nostalgic painted background",
        "motion": "restrained hand-drawn cel motion, natural blink and fabric movement, gentle atmospheric pan, very subtle film texture, stable linework and character proportions",
    },
    "painterly": {
        "label": "Painterly / Nature",
        "image": "hand-painted 2D anime background, soft watercolor texture, lush natural details, warm sunlight, gentle shadows, organic brushwork, peaceful storybook atmosphere",
        "motion": "leaves and grass sway in a soft breeze, natural breathing and expression changes, drifting dust in sunlight, slow graceful camera pan, preserve painterly texture",
    },
    "manga_sketch": {
        "label": "Sketch / Manga",
        "image": "2D anime pencil and ink sketch, expressive clean line art, manga cross-hatching, monochrome with restrained accent tones, subtle paper texture, carefully composed manga panel",
        "motion": "subtle hand-drawn line variation, expressive pose changes, restrained ink-particle atmosphere, deliberate camera push, preserve readable anatomy and line continuity",
    },
    "bold_action": {
        "label": "Bold Action",
        "image": "dynamic 2D action anime keyframe, bold controlled lineart, high-contrast cel shading, dramatic rim lighting, intense shadows, energetic perspective, crisp silhouette",
        "motion": "clear readable action arcs, responsive body weight shifts, clothing and hair react to movement, controlled impact accents and camera movement, preserve anatomy and screen direction",
    },
    "lofi": {
        "label": "Lo-Fi / Chill",
        "image": "cozy lo-fi 2D anime scene, twilight or night palette, soft violet and blue tones, warm window or neon glow, rain reflections, calm detailed background art",
        "motion": "steady gentle rain, subtle neon reflections, soft steam or breath, minimal natural character movement, slow camera drift, seamless calm loop",
    },
}

# The first matching mood is used; explicit project-level styles always override auto.
_MOOD_RULES = (
    ("bold_action", {"fight", "battle", "attack", "chase", "run", "explosion", "action", " संघर्ष"}),
    ("lofi", {"rain", "night", "midnight", "study", "sleep", "calm", "quiet", "relax", "neon"}),
    ("retro_90s", {"memory", "flashback", "childhood", "nostalgia", "remember", "1990s"}),
    ("painterly", {"nature", "forest", "garden", "village", "peaceful", "sunrise", "sunset", "leaves"}),
    ("manga_sketch", {"manga", "sketch", "monochrome", "ink", "pencil", "storyboard"}),
    ("modern_cinematic", {"love", "romantic", "romance", "sad", "emotional", "dramatic", "hope", "reunion"}),
)


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", str(value).lower()))


def choose_style(scene: dict[str, Any], project_style: str | None = None) -> str:
    """Choose one stable style; explicit project style wins over mood inference."""
    if project_style and project_style != "auto":
        if project_style not in STYLE_PRESETS:
            raise ValueError(f"Unknown anime style preset: {project_style}")
        return project_style
    text = " ".join(str(scene.get(key, "")) for key in ("action", "emotion", "visual_description", "setting", "mood"))
    words = _tokens(text)
    for style, keywords in _MOOD_RULES:
        if words & keywords:
            return style
    return "modern_cinematic"


def build_scene_prompts(
    scene: dict[str, Any],
    character_description: str,
    *,
    project_style: str = "auto",
    locked_style: str | None = None,
) -> dict[str, str]:
    """Compile reusable image and motion prompts with a project style lock."""
    style = locked_style or choose_style(scene, project_style)
    if style not in STYLE_PRESETS:
        raise ValueError(f"Unknown locked anime style: {style}")
    preset = STYLE_PRESETS[style]
    action = str(scene.get("action") or scene.get("visual_description") or "natural story action").strip()
    expression = str(scene.get("emotion") or "subtle, believable expression").strip()
    setting = str(scene.get("setting") or scene.get("background") or "story environment").strip()
    camera = str(scene.get("camera") or scene.get("camera_angle") or "cinematic medium shot").strip()
    lighting = str(scene.get("lighting") or scene.get("mood") or expression).strip()
    character = character_description.strip() or "approved recurring character design"
    image_prompt = (
        f"{preset['image']}. {camera}. {character} performing {action}, "
        f"with {expression} expression, in {setting}. Lighting and atmosphere: {lighting}. "
        "Keep the approved face, hairstyle, body proportions, costume, palette and identifying details unchanged. "
        "One coherent 2D anime frame, clean anatomy, no text, no watermark."
    )
    motion_prompt = (
        f"{preset['motion']}. Character action: {action}. Facial acting: {expression}. "
        f"Background motion: {str(scene.get('environment_motion') or 'only story-motivated ambient movement')}. "
        f"Camera: {camera}. Mood: {lighting}. "
        "Animate actual character body parts and facial expression, not only a zoom over a still. "
        "Maintain exact character identity, costume, proportions, screen direction and scene continuity; "
        "avoid morphing, flicker, extra limbs, rubber motion and unintended cuts."
    )
    return {"style": style, "style_label": preset["label"],
            "image_prompt": image_prompt, "motion_prompt": motion_prompt}


def compile_script_scenes(
    scenes: list[dict[str, Any]], character_bible: dict[str, Any],
    project_style: str = "auto",
) -> dict[str, Any]:
    """Compile all scenes and lock one style for the full episode."""
    characters = character_bible.get("characters", [])
    by_id = {}
    for character in characters:
        if isinstance(character, dict):
            key = str(character.get("id") or character.get("name") or "")
            by_id[key] = ". ".join(str(character.get(k, "")).strip() for k in
                                   ("name", "face_and_hair", "body_and_posture", "fixed_costume",
                                    "distinctive_details") if str(character.get(k, "")).strip())
    first = scenes[0] if scenes else {}
    locked = choose_style(first, project_style)
    compiled = []
    for scene in scenes:
        refs = scene.get("characters") or []
        descriptions = []
        for ref in refs:
            key = str(ref.get("id") or ref.get("name") or "") if isinstance(ref, dict) else str(ref)
            if key in by_id and by_id[key]:
                descriptions.append(by_id[key])
        result = build_scene_prompts(scene, " | ".join(descriptions), locked_style=locked)
        compiled.append({**scene, **result})
    return {"project_style": locked, "style_locked": True, "scenes": compiled}
