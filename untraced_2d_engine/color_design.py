"""Biology-informed character, costume, organ and scene-light color design."""
from __future__ import annotations

import re
from typing import Any

COLOR_NAMES = {
    "black": (35, 38, 45), "काळा": (35, 38, 45),
    "navy": (31, 52, 83), "teal": (35, 128, 125), "rose": (190, 104, 125), "blue": (47, 91, 150), "निळा": (47, 91, 150),
    "red": (150, 48, 54), "लाल": (150, 48, 54),
    "maroon": (105, 39, 53), "green": (54, 103, 72), "हिरवा": (54, 103, 72),
    "olive": (104, 105, 58), "white": (220, 222, 218), "पांढरा": (220, 222, 218),
    "grey": (112, 120, 130), "gray": (112, 120, 130), "brown": (105, 70, 49),
    "yellow": (190, 151, 55), "orange": (190, 100, 43), "purple": (95, 67, 130),
    "pink": (184, 112, 133), "beige": (177, 153, 119), "cream": (218, 204, 174),
}
SKIN_TONES = {
    "very fair": (238, 205, 183), "fair": (225, 184, 153),
    "light": (218, 174, 139), "wheatish": (190, 139, 104),
    "medium": (177, 119, 83), "brown": (139, 88, 59),
    "deep": (91, 55, 40), "dark": (91, 55, 40),
}
# Reference gross-anatomy colors; educational display metadata only.
ORGAN_COLORS = {
    "heart": "#8F2635", "liver": "#70402F", "lungs": "#D98F91",
    "kidneys": "#713B3D", "spleen": "#66334B", "stomach": "#D9A18E",
    "small_intestine": "#D99B86", "large_intestine": "#B97968",
    "brain": "#D9A6A2", "skeletal_muscle": "#A94442",
    "bone": "#E6DCC5", "tendon": "#E8DCCB", "fat": "#E9D58C",
}


def _find_color(text: str, default: tuple[int, int, int]) -> tuple[int, int, int]:
    for name, rgb in COLOR_NAMES.items():
        if re.search(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", text):
            return rgb
    return default


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, round(channel * factor))) for channel in rgb)


def resolve_character_palette(description: str, scene_description: str = "") -> dict[str, Any]:
    """Resolve explicit identity/costume descriptors and scene lighting into stable colors."""
    text = (description or "").lower()
    scene = (scene_description or "").lower()
    skin = next(
        (rgb for name, rgb in SKIN_TONES.items()
         if re.search(r"(?<![a-z])" + re.escape(name) + r"(?:\s+brown)?\s+(?:skin|complexion)", text)),
        (177, 119, 83),
    )
    hair_text = text.split("hair", 1)[0] if "hair" in text else text
    hair = _find_color(hair_text, (43, 31, 28))
    garment_match = re.search(r"((?:[a-z]+\s+){0,3}(?:raincoat|rain jacket|jacket|hoodie|shirt|t-shirt|coat|uniform|dress|kurta|kurti|overshirt|sweater|trousers|pants|saree|पावसाचा कोट|शर्ट|कुर्ता))", text)
    garment_text = garment_match.group(1) if garment_match else text
    outfit = _find_color(garment_text, (35, 57, 82))
    if any(word in garment_text for word in ("raincoat", "rain jacket", "waterproof", "पावसाचा कोट")):
        outfit = _find_color(garment_text, (38, 65, 91))
    if any(word in text for word in ("uniform", "police", "रेल्वे कर्मचारी")) and outfit == (35, 57, 82):
        outfit = (42, 65, 88)
    # Secondary costume color is resolved independently for layered garments.
    scarf_match = re.search(r"((?:[a-z]+\s+){0,2}(?:scarf|dupatta))", text)
    scarf_text = scarf_match.group(1) if scarf_match else text
    scarf = _find_color(scarf_text, (190, 104, 125))
    trim = _shade(outfit, 1.35)
    shadow = _shade(outfit, 0.58)
    skin_shadow = _shade(skin, 0.78)
    skin_highlight = tuple(min(255, round(c * 1.12 + 8)) for c in skin)
    if any(word in scene for word in ("night", "midnight", "रात्र", "अंधार")):
        light = "cool_night"
        ambient = (0.76, 0.84, 1.0)
        accent = (235, 166, 103)
    elif any(word in scene for word in ("sunset", "sunrise", "सूर्यास्त", "सूर्योदय")):
        light = "warm_golden"
        ambient = (1.0, 0.86, 0.70)
        accent = (255, 190, 112)
    elif any(word in scene for word in ("rain", "rainy", "storm", "पाऊस", "पावस", "fog", "mist", "धुक")):
        light = "cool_overcast"
        ambient = (0.82, 0.89, 0.98)
        accent = (225, 185, 132)
    else:
        light = "neutral_day"
        ambient = (1.0, 1.0, 1.0)
        accent = (255, 220, 170)
    return {
        "skin": skin, "skin_shadow": skin_shadow, "skin_highlight": skin_highlight,
        "hair": hair, "outfit": outfit, "outfit_trim": trim, "outfit_shadow": shadow, "scarf": scarf,
        "light_profile": light, "ambient_rgb": ambient, "accent_rgb": accent,
        "organs": dict(ORGAN_COLORS),
        "organ_display_policy": "hidden_unless_explicit_anatomy_cutaway",
    }
