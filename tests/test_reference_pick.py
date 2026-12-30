"""Choosing the best part of a long recording (synthetic voices, no model needed)."""
from __future__ import annotations

import numpy as np
import soundfile as sf

from app.core import audio_utils, reference_pick
from app.core.reference_pick import median_pitch, pick_reference

SR = 24000


def talk(seconds: float, pitch: float, seed: int = 0) -> np.ndarray:
    """1.5 s 'phrases' of a buzzy tone with 0.6 s pauses."""
    rng = np.random.default_rng(seed)
    out: list[np.ndarray] = []
    while sum(map(len, out)) < seconds * SR:
        t = np.arange(int(1.5 * SR)) / SR
        out.append(sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 6)) * 0.15)
        out.append(rng.normal(0, 1e-4, int(0.6 * SR)))
    return np.concatenate(out)[: int(seconds * SR)].astype(np.float32)


def fake_embed(audio, sr):
    """Two 'speakers' told apart by pitch."""
    v = np.array([1.0, 0.0]) if median_pitch(audio, sr) < 160 else np.array([0.6, 0.8])
    return v


def test_untypical_start_is_replaced():
    audio = np.concatenate([talk(20, 220), talk(80, 130, 1)])
    picked = pick_reference(audio, SR, 30, fake_embed)
    assert picked is not None and 25 < len(picked) / SR <= 30
    assert abs(median_pitch(picked[: 10 * SR], SR) - 130) < 5
    quiet = np.abs(picked[: 10 * SR]).reshape(-1, SR // 100).max(axis=1) < 0.01      # 10 ms steps
    runs = max(len(r) for r in "".join("x" if q else " " for q in quiet).split())
    assert runs <= 34                                                                # pauses were shortened


def test_typical_start_is_kept():
    assert pick_reference(talk(90, 130), SR, 30, fake_embed) is None
    assert pick_reference(talk(8, 130), SR, 30, fake_embed) is None                  # too short to choose
    assert pick_reference(np.zeros(5 * SR, dtype=np.float32), SR, 30, fake_embed) is None


def test_clean_reference_uses_the_best_part(tmp_path, monkeypatch):
    src = tmp_path / "long.wav"
    sf.write(str(src), np.concatenate([talk(20, 220), talk(80, 130, 1)]), SR)
    monkeypatch.setattr(reference_pick, "voice_embedder", lambda: fake_embed)
    result = audio_utils.clean_reference(src, SR, out_path=tmp_path / "ref.wav")
    audio, _ = sf.read(str(result.path), dtype="float32")
    assert result.duration <= 30 and abs(median_pitch(audio[: 10 * SR], SR) - 130) < 5
    assert any("most typical" in w for w in result.warnings)

    def broken():
        raise RuntimeError("no model")

    monkeypatch.setattr(reference_pick, "voice_embedder", broken)                    # falls back to the start
    result = audio_utils.clean_reference(src, SR, out_path=tmp_path / "ref2.wav")
    assert any("Only the first 30 s" in w for w in result.warnings)
