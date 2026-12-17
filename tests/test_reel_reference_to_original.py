from __future__ import annotations

import json
from pathlib import Path

import pytest

from services import reel_reference_to_original as reference


def test_probe_duration_rejects_out_of_range(monkeypatch, tmp_path: Path):
    class Result:
        stdout = "181.0"
    monkeypatch.setattr(reference.subprocess, "run", lambda *a, **k: Result())
    with pytest.raises(ValueError, match="between 3 seconds"):
        reference.probe_duration(tmp_path / "source.mp4")


def test_extract_reference_frames_samples_multiple_points(monkeypatch, tmp_path: Path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    calls = []
    def fake_run(command, **kwargs):
        calls.append(command)
        Path(command[-1]).write_bytes(b"x" * 2048)
    monkeypatch.setattr(reference, "probe_duration", lambda _: 24.0)
    monkeypatch.setattr(reference.subprocess, "run", fake_run)
    frames = reference.extract_reference_frames(source, tmp_path / "frames", count=4)
    assert len(frames) == 4
    assert len(calls) == 4
    assert len({call[call.index("-ss") + 1] for call in calls}) == 4


def test_call_gemini_requires_complete_original_pack(monkeypatch, tmp_path: Path):
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"image-bytes")
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self):
            return json.dumps({"candidates":[{"content":{"parts":[{"text":json.dumps({
                "style_guide":{"mood":"cinematic"},
                "original_script":"A fresh original hook and payoff.",
                "shot_plan":[{"shot":1},{"shot":2},{"shot":3}]
            })}]}}]}).encode()
    monkeypatch.setattr(reference, "urlopen", lambda *a, **k: Response())
    result = reference.call_gemini("analyze", [frame], "test-key")
    assert result["style_guide"]["mood"] == "cinematic"
    assert len(result["shot_plan"]) == 3


def test_call_gemini_rejects_incomplete_json(monkeypatch, tmp_path: Path):
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"image-bytes")
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self):
            return json.dumps({"candidates":[{"content":{"parts":[{"text":'{"original_script":"x"}'}]}}]}).encode()
    monkeypatch.setattr(reference, "urlopen", lambda *a, **k: Response())
    with pytest.raises(RuntimeError, match="incomplete"):
        reference.call_gemini("analyze", [frame], "test-key")



def test_free_provider_fallback_uses_optional_gemini_only_after_groq_failure(monkeypatch, tmp_path: Path):
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"frame")
    monkeypatch.setenv("GOOGLE_API_KEY", "gemini-test")
    monkeypatch.setenv("UNTRACED_ALLOW_GEMINI_FREE_TIER", "1")
    monkeypatch.setenv("GROQ_API_KEY", "groq-test")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    calls = []

    def fail_groq(provider, *args):
        calls.append(provider)
        raise RuntimeError("Groq free quota exceeded")

    def succeed_gemini(*args):
        calls.append("gemini")
        return {
            "style_guide": {"mood": "cinematic"},
            "original_script": "A new original script.",
            "shot_plan": [{"shot": 1}, {"shot": 2}, {"shot": 3}],
        }

    monkeypatch.setattr(reference, "call_gemini", succeed_gemini)
    monkeypatch.setattr(reference, "call_openai_vision", fail_groq)
    result, provider = reference.call_reference_ai_with_fallback("prompt", [frame])
    assert calls == ["groq", "gemini"]
    assert provider == "gemini"
    assert result["analysis_provider"] == "gemini"

def test_free_provider_fallback_rejects_paid_only_or_missing_keys(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("UNTRACED_ALLOW_GEMINI_FREE_TIER", raising=False)
    with pytest.raises(RuntimeError, match="No free vision provider configured"):
        reference.call_reference_ai_with_fallback("prompt", [])


def test_free_provider_fallback_tries_openrouter_after_gemini_and_groq_fail(monkeypatch, tmp_path: Path):
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"frame")
    monkeypatch.setenv("GOOGLE_API_KEY", "gemini-test")
    monkeypatch.delenv("UNTRACED_ALLOW_GEMINI_FREE_TIER", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "groq-test")
    monkeypatch.setenv("OPENROUTER_API_KEY", "openrouter-test")
    attempts = []

    def fail_gemini(*args):
        attempts.append("gemini")
        raise RuntimeError("quota")

    def fake_openai(provider, *args):
        attempts.append(provider)
        if provider == "groq":
            raise RuntimeError("rate limited")
        return {
            "style_guide": {"mood": "dark"},
            "original_script": "An original hook and payoff.",
            "shot_plan": [{"shot": 1}, {"shot": 2}, {"shot": 3}],
        }

    monkeypatch.setattr(reference, "call_gemini", fail_gemini)
    monkeypatch.setattr(reference, "call_openai_vision", fake_openai)
    result, provider = reference.call_reference_ai_with_fallback("prompt", [frame])
    assert attempts == ["groq", "openrouter"]
    assert provider == "openrouter"
    assert result["style_guide"]["mood"] == "dark"
