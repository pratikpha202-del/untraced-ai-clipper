"""Consent-gated local voice cloning adapter for the official AI4Bharat IndicF5 model.

The speaker reference WAV and transcript remain on the render machine. This
adapter performs no upload, hosted inference, or automatic model download.
"""
from __future__ import annotations

import wave
from pathlib import Path
from typing import Any


class IndicF5VoiceError(RuntimeError):
    """Raised when local voice-cloning configuration or synthesis fails."""


class IndicF5VoiceCloneSynthesizer:
    """DialogueAudioPipeline-compatible IndicF5 zero-shot voice synthesizer.

    reference_profiles maps voice IDs to {"audio_path": "...", "transcript": "...",
    "language": "mr"}. Each reference must be a clean WAV and its exact transcript.
    """

    SUPPORTED_LANGUAGES = {"mr", "hi", "en", "as", "bn", "gu", "kn", "ml", "or", "pa", "ta", "te"}

    def __init__(self, reference_profiles: dict[str, dict[str, Any]], *,
                 consent_confirmed: bool = False, model: Any = None,
                 model_id: str = "ai4bharat/IndicF5") -> None:
        if consent_confirmed is not True:
            raise IndicF5VoiceError("explicit speaker consent is required before voice cloning")
        if not isinstance(reference_profiles, dict) or not reference_profiles:
            raise IndicF5VoiceError("at least one local speaker reference profile is required")
        self.profiles: dict[str, dict[str, Any]] = {}
        for voice_id, profile in reference_profiles.items():
            if not isinstance(voice_id, str) or not voice_id.strip() or not isinstance(profile, dict):
                raise IndicF5VoiceError("each voice profile requires a non-empty ID and object")
            language = str(profile.get("language", "")).strip().lower()
            transcript = str(profile.get("transcript", "")).strip()
            raw_path = profile.get("audio_path")
            if language not in self.SUPPORTED_LANGUAGES:
                raise IndicF5VoiceError(f"unsupported IndicF5 language for {voice_id}")
            if not transcript or not isinstance(raw_path, str) or not raw_path.strip():
                raise IndicF5VoiceError(f"{voice_id} requires a reference WAV and exact transcript")
            path = Path(raw_path).expanduser().resolve()
            if path.suffix.lower() != ".wav" or not path.is_file():
                raise IndicF5VoiceError(f"{voice_id} reference must be an existing local WAV file")
            if path.stat().st_size < 2048 or path.stat().st_size > 25 * 1024 * 1024:
                raise IndicF5VoiceError(f"{voice_id} reference WAV must be between 2 KB and 25 MB")
            try:
                with wave.open(str(path), "rb") as wav:
                    if wav.getnframes() <= 0 or wav.getframerate() < 16000:
                        raise IndicF5VoiceError(f"{voice_id} reference WAV is empty or below 16 kHz")
            except (wave.Error, OSError) as exc:
                raise IndicF5VoiceError(f"{voice_id} reference is not a readable WAV: {exc}") from exc
            self.profiles[voice_id.strip()] = {
                "audio_path": str(path), "transcript": transcript, "language": language
            }
        self.model_id = model_id
        self._model = model

    def _load_model(self):
        if self._model is None:
            try:
                from transformers import AutoModel
            except ImportError as exc:
                raise IndicF5VoiceError("Install the official IndicF5 runtime in the local render environment") from exc
            try:
                self._model = AutoModel.from_pretrained(self.model_id, trust_remote_code=True)
            except Exception as exc:
                raise IndicF5VoiceError(f"could not load local IndicF5 model: {exc}") from exc
        return self._model

    def __call__(self, text: str, language: str, voice_id: str, output_path: str | Path):
        text = str(text).strip()
        language = str(language).strip().lower()
        if not text:
            raise IndicF5VoiceError("synthesis text must not be empty")
        if language not in self.SUPPORTED_LANGUAGES:
            raise IndicF5VoiceError(f"unsupported IndicF5 language: {language}")
        profile = self.profiles.get(str(voice_id).strip())
        if profile is None:
            raise IndicF5VoiceError(f"unknown local voice profile: {voice_id}")
        if profile["language"] != language:
            raise IndicF5VoiceError(f"voice profile {voice_id} is recorded for {profile['language']}, not {language}")
        try:
            import numpy as np
            import soundfile as sf
        except ImportError as exc:
            raise IndicF5VoiceError("Install numpy and soundfile in the local IndicF5 environment") from exc
        try:
            audio = self._load_model()(text, ref_audio_path=profile["audio_path"], ref_text=profile["transcript"])
            samples = np.asarray(audio)
            if samples.ndim > 1:
                samples = samples.reshape(-1)
            if samples.size == 0:
                raise IndicF5VoiceError("IndicF5 returned empty audio")
            if samples.dtype == np.int16:
                samples = samples.astype(np.float32) / 32768.0
            else:
                samples = samples.astype(np.float32)
            if not np.isfinite(samples).all():
                raise IndicF5VoiceError("IndicF5 returned non-finite audio samples")
            destination = Path(output_path).expanduser().resolve()
            destination.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(destination), samples, 24000)
            if not destination.is_file() or destination.stat().st_size <= 44:
                raise IndicF5VoiceError("IndicF5 did not create a valid WAV file")
            return {"output_file": str(destination), "sample_rate": 24000,
                    "duration_seconds": float(samples.size) / 24000.0,
                    "model": self.model_id, "voice_id": str(voice_id),
                    "language": language, "reference_audio_stays_local": True}
        except IndicF5VoiceError:
            raise
        except Exception as exc:
            raise IndicF5VoiceError(f"IndicF5 synthesis failed: {exc}") from exc
