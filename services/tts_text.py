"""Safe, language-preserving cleanup for spoken TTS text."""
from __future__ import annotations

import re
import unicodedata

# Only remove clearly non-spoken production cues; ordinary parenthetical dialogue stays.
_STAGE_CUE = re.compile(
    r"^\s*(?:pause|short pause|long pause|beat|silence|laughs?|laughing|chuckles?|"
    r"chuckling|sighs?|sobbing|cries?|crying|gasps?|coughs?|breathes?|"
    r"whispers?|shouts?|music|sfx|sound effect|हसतो|हसते|हसत|थांबतो|थांबते|"
    r"उसासा|रडतो|रडते|कुजबुजतो|कुजबुजते|हँसता है|हँसती है|रुकता है|रुकती है|"
    r"साँस लेता है|साँस लेती है|रोता है|रोती है)\s*$",
    re.IGNORECASE,
)
_CUE_BLOCK = re.compile(r"[\[(]([^\]\)]{1,48})[\])]")
_HTML_TAG = re.compile(r"<[^>]{1,200}>")
_MARKDOWN = re.compile(r"(?<!\w)[*_~]{1,3}|[*_~]{1,3}(?!\w)")
_WHITESPACE = re.compile(r"\s+")
_PUNCTUATION_SPACE = re.compile(r"\s+([,.;:!?।])")


def sanitize_tts_text(value: object) -> str:
    """Normalize text and remove known stage directions without translating it."""
    text = unicodedata.normalize("NFC", str(value or ""))
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = _HTML_TAG.sub(" ", text)
    text = _MARKDOWN.sub("", text)

    def remove_cue(match: re.Match[str]) -> str:
        return " " if _STAGE_CUE.fullmatch(match.group(1).strip()) else match.group(0)

    text = _CUE_BLOCK.sub(remove_cue, text)
    text = _WHITESPACE.sub(" ", text).strip()
    text = _PUNCTUATION_SPACE.sub(r"\1", text)
    if not text:
        raise ValueError("TTS text is empty after removing non-spoken directions")
    return text
