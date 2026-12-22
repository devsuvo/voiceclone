"""Test setup: temp data folder + FakeEngine. Must run before the app is imported."""
from __future__ import annotations

import io
import os
import shutil
import tempfile
import time

import numpy as np
import pytest
import soundfile as sf

_TMP = tempfile.mkdtemp(prefix="voiceclone_tests_")
os.environ["VOICE_CLONE_DATA_DIR"] = _TMP
os.environ["VOICE_CLONE_ENGINE"] = "fake"

from app.engines import register_engine  # noqa: E402
from tests.fake_engine import FakeEngine  # noqa: E402

register_engine("fake", FakeEngine)

# Tests never load a real model: keep only the fake engine registered.
import app.engines as _engines  # noqa: E402

for _name in [n for n in _engines.list_engines() if n != "fake"]:
    _engines._REGISTRY.pop(_name)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
    shutil.rmtree(_TMP, ignore_errors=True)


def make_wav(seconds: float = 6.0, sr: int = 22050, amplitude: float = 0.3) -> bytes:
    """A speech-like test tone (two sines with a slow tremolo), as WAV bytes."""
    t = np.arange(int(seconds * sr)) / sr
    audio = amplitude * (0.6 * np.sin(2 * np.pi * 180 * t) + 0.4 * np.sin(2 * np.pi * 440 * t))
    audio *= 0.75 + 0.25 * np.sin(2 * np.pi * 3 * t)
    buf = io.BytesIO()
    sf.write(buf, audio.astype(np.float32), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


@pytest.fixture
def wav_bytes() -> bytes:
    return make_wav()


@pytest.fixture
def voice(client, wav_bytes) -> dict:
    r = client.post("/api/voices", files={"file": ("me.wav", wav_bytes, "audio/wav")},
                    data={"name": "Test Voice", "language": "en", "consent_confirmed": "true"})
    assert r.status_code == 201, r.text
    return r.json()


def wait_for_job(client, job_id: int, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish: {job}")
