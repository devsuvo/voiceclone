"""Device choice works on any OS (Windows CPU here, Apple 'mps' on a Mac)."""
import torch

from app.core import config


def test_cpu_is_always_allowed():
    assert config.get_device("cpu") == "cpu"


def test_mps_falls_back_to_cpu_when_missing(monkeypatch):
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: False)
    assert config.get_device("mps") == "cpu"


def test_mps_used_when_available(monkeypatch):
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: True)
    assert config.get_device("mps") == "mps"


def test_auto_without_gpu_is_cpu(monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.delenv("VOICE_CLONE_DEVICE", raising=False)
    assert config.get_device("auto") == "cpu"


def test_mps_device_info():
    assert config.device_info("mps")["gpu_name"] == "Apple Silicon GPU (mps)"
