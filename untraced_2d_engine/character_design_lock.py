"""Reusable visual identity locks for the UNTRACED Pratu/Rutuja anime cast."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

ART_STYLE = {
    "name": "modern_2d_anime_webtoon",
    "line_art": "clean dark expressive outlines",
    "shading": "smooth soft cel-shading with ambient occlusion",
    "finish": "high-detail semi-realistic anime illustration",
    "lighting": "warm cinematic key light with soft bounce and gentle rim light",
    "consistency": "preserve face shape, eye design, hair silhouette, body proportions and costume colors across every shot",
    "scene_rule": "change environment, pose, expression and camera only; never redesign a locked character",
}

CHARACTER_DESIGNS: dict[str, dict[str, Any]] = {
    "pratu": {
        "display_name": "Pratu",
        "identity_lock": True,
        "age_appearance": "young adult Indian man, early 20s",
        "description": "young Indian man, warm wheatish skin, messy voluminous black hair, expressive dark-brown eyes, dark forest-green overshirt, off-white crew-neck T-shirt, charcoal trousers, white sneakers, black wristwatch",
        "face": "soft angular youthful face, thick eyebrows, expressive dark-brown eyes, gentle natural smile",
        "identity_anchors": {
            "face_shape": "soft youthful oval with a gently defined jaw; do not make the face round or sharply mature",
            "eyes": "expressive dark-brown almond-shaped eyes with stable spacing and size",
            "eyebrows": "thick natural dark eyebrows",
            "nose_and_mouth": "subtle natural nose; relaxed lips and gentle smile",
            "skin_tone": "warm wheatish medium-light brown; keep consistent under different lighting",
            "hair_silhouette": "voluminous messy black hair with lifted crown and loose textured strands",
            "build_and_proportions": "slim-average young adult build; natural head-to-body ratio and consistent shoulder width",
        },
        "hair": "voluminous messy black hair with loose textured strands",
        "skin_description": "warm wheatish skin",
        "outfit": {
            "outer": "dark forest-green unbuttoned overshirt, sleeves rolled to mid-forearm",
            "inner": "plain off-white crew-neck T-shirt",
            "trousers": "dark charcoal straight/slim-fit trousers",
            "shoes": "clean white sneakers",
            "accessories": ["black analog wristwatch on left wrist"],
        },
        "palette": {
            "skin": [190, 139, 104], "skin_shadow": [148, 108, 81],
            "skin_highlight": [221, 164, 131], "hair": [27, 25, 25],
            "outfit": [42, 76, 52], "outfit_trim": [72, 112, 79],
            "outfit_shadow": [24, 44, 30], "scarf": [42, 76, 52],
        },
        "pose_language": "relaxed confident walk; one hand may rest in trouser pocket; affectionate side glance toward Rutuja",
        "negative_constraints": ["no navy overshirt", "no teal kurta", "no random costume changes", "no hairstyle changes", "no face-shape changes", "no sudden body-proportion changes"],
    },
    "rutuja": {
        "display_name": "Rutuja",
        "identity_lock": True,
        "age_appearance": "young adult Indian woman, early 20s",
        "description": "young Indian woman, warm wheatish skin, long wavy dark-brown middle-parted hair, expressive dark eyes, dusty mauve three-quarter-sleeve top, cream-beige wide-leg trousers, white sneakers, taupe crossbody bag, tiny gold stud earrings",
        "face": "soft youthful face, large expressive dark-brown eyes, gentle natural smile",
        "identity_anchors": {
            "face_shape": "soft youthful oval face with gentle cheeks and a delicate jawline",
            "eyes": "large expressive dark-brown eyes with stable size, shape and spacing",
            "eyebrows": "natural softly defined dark eyebrows",
            "nose_and_mouth": "small natural nose; soft lips and gentle smile",
            "skin_tone": "warm wheatish medium-light brown; keep consistent under different lighting",
            "hair_silhouette": "long wavy dark-brown hair, middle part, flowing below the shoulders; preserve length and wave pattern",
            "build_and_proportions": "slim-average young adult build; natural head-to-body ratio and consistent shoulder/hip proportions",
        },
        "hair": "long wavy dark-brown hair, middle part, flowing consistent silhouette",
        "skin_description": "warm wheatish skin",
        "outfit": {
            "top": "dusty mauve/rose-pink three-quarter-sleeve top",
            "trousers": "high-waisted cream-beige wide-leg pleated trousers",
            "shoes": "clean white casual sneakers",
            "accessories": ["tiny gold stud earrings", "taupe crossbody shoulder bag"],
        },
        "palette": {
            "skin": [190, 139, 104], "skin_shadow": [148, 108, 81],
            "skin_highlight": [221, 164, 131], "hair": [62, 39, 32],
            "outfit": [177, 112, 126], "outfit_trim": [215, 158, 169],
            "outfit_shadow": [103, 65, 73], "scarf": [177, 112, 126],
        },
        "pose_language": "graceful natural walk; relaxed shoulders; soft forward gaze or gentle glance toward Pratu",
        "negative_constraints": ["no teal kurti", "no rose dupatta", "no random costume changes", "no short or straight hair", "no face-shape changes", "no sudden body-proportion changes"],
    },
}


def get_character_design(character_id: str) -> dict[str, Any]:
    """Return an isolated copy so scene compilation cannot mutate the master identity."""
    try:
        return deepcopy(CHARACTER_DESIGNS[character_id])
    except KeyError as exc:
        raise ValueError(f"Unknown locked character: {character_id}") from exc


def character_visual_metadata() -> dict[str, Any]:
    """Return the complete reusable cast bible for every generated scene/project."""
    return {
        "art_style": deepcopy(ART_STYLE),
        "character_designs": deepcopy(CHARACTER_DESIGNS),
        "identity_policy": {
            "stable_character_ids": True,
            "preserve_identity_across_scenes": True,
            "scene_changes_allowed": ["background", "camera", "pose", "expression", "lighting"],
            "identity_changes_forbidden": ["face_shape", "eye_design", "hair_silhouette", "skin_tone", "body_proportions"],
        },
    }
