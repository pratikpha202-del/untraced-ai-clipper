from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tools" / "kaggle_see_through_runner.py"
SPEC = importlib.util.spec_from_file_location("kaggle_see_through_runner", MODULE_PATH)
runner = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(runner)


@pytest.mark.parametrize("resolution", [768, 896, 1024, 1280])
def test_supported_kaggle_resolutions_are_accepted(resolution):
    assert runner.validate_resolution(resolution) == resolution


@pytest.mark.parametrize("resolution", [0, 512, 1536, 2048, -1])
def test_unsupported_kaggle_resolutions_are_rejected(resolution):
    with pytest.raises(ValueError, match="resolution must be one of"):
        runner.validate_resolution(resolution)


def test_gpu_check_fails_closed_when_kaggle_gpu_is_disabled(monkeypatch):
    fake_torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False))
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    with pytest.raises(RuntimeError, match="Enable GPU accelerator"):
        runner.check_gpu()


def test_gpu_check_rejects_insufficient_free_vram(monkeypatch):
    fake_cuda = SimpleNamespace(
        is_available=lambda: True,
        get_device_properties=lambda index: SimpleNamespace(name="Fake GPU"),
        mem_get_info=lambda index: (8 * 1024**3, 16 * 1024**3),
    )
    fake_torch = SimpleNamespace(cuda=fake_cuda, __version__="test")
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    with pytest.raises(RuntimeError, match="only 8.0 GiB free"):
        runner.check_gpu(min_free_gib=9.0)


def test_gpu_check_reports_device_and_memory(monkeypatch):
    fake_cuda = SimpleNamespace(
        is_available=lambda: True,
        get_device_properties=lambda index: SimpleNamespace(name="Fake T4"),
        mem_get_info=lambda index: (12 * 1024**3, 16 * 1024**3),
    )
    fake_torch = SimpleNamespace(cuda=fake_cuda, __version__="2.8.0+cu128")
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    result = runner.check_gpu(min_free_gib=9.0)
    assert result["device"] == "Fake T4"
    assert result["free_vram_gib"] == 12.0
    assert result["total_vram_gib"] == 16.0
