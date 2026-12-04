# Character Voice Request Compiler

## Implemented
- Provider-neutral TTS request compilation from validated scene-performance cues.
- Stable character and voice IDs carried into every request.
- Marathi, Hindi and English language normalization and per-character language checks.
- Emotion, intensity, delivery and abstract voice direction passed through for provider adapters.
- Exact source-script offsets attached to every dialogue chunk.
- Long dialogue chunking preserves every original character, including spaces and newlines; concatenated chunks equal the original dialogue exactly.
- No network calls or paid generation are made by this compiler.

## Existing TTS
The repository already contains `services/gemini_tts.py`, which performs Gemini narration generation. This module does not replace it or claim to integrate character-specific emotion controls into its API. A tested adapter is still required to translate these requests into provider-specific synthesis calls and verify real voice/language availability.

## Not implemented
No audio is synthesized here; no real male/female voice identity, voice cloning, phoneme alignment, audio mixing or lip-sync is produced. Provider execution must be added separately and must preserve the source text and character voice identity.
