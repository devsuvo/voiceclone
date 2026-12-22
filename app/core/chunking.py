"""Sentence-aware text chunking and audio joining for long text."""
from __future__ import annotations

import re

import numpy as np

from app.core.text_bn import split_bangla_sentences

_ABBREV_END = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|vs|etc|No|Md|e\.g|i\.e)\.$", re.IGNORECASE)
# sentence end: . ! ? (also 。！？ and the danda ।) followed by whitespace
_SPLIT_RE = re.compile(r"(?<=[.!?。！？।])\s+")


def split_sentences(text: str, language: str = "en") -> list[str]:
    if language == "bn":
        return split_bangla_sentences(text)
    out: list[str] = []
    for line in re.split(r"[\r\n]+", text):
        carry = ""
        for part in _SPLIT_RE.split(line):
            part = f"{carry} {part}".strip() if carry else part.strip()
            if not part:
                continue
            if _ABBREV_END.search(part):          # "Dr." is not the end of a sentence
                carry = part
                continue
            carry = ""
            out.append(part)
        if carry:
            out.append(carry)
    return out


def _split_long(sentence: str, max_chars: int) -> list[str]:
    """Break one over-long sentence on commas / semicolons, then on spaces."""
    pieces = [p.strip() for p in re.split(r"(?<=[,;:،—–])\s+", sentence) if p.strip()]
    out: list[str] = []
    for piece in pieces:
        while len(piece) > max_chars:
            cut = piece.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            out.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        if piece:
            out.append(piece)
    return out


def chunk_text(text: str, language: str = "en", max_chars: int = 250) -> list[str]:
    """Pack whole sentences into chunks of at most ``max_chars`` characters."""
    chunks: list[str] = []
    current = ""
    for sentence in split_sentences(text, language):
        parts = [sentence] if len(sentence) <= max_chars else _split_long(sentence, max_chars)
        for part in parts:
            if current and len(current) + 1 + len(part) > max_chars:
                chunks.append(current)
                current = part
            else:
                current = f"{current} {part}".strip()
    if current:
        chunks.append(current)
    return chunks


def join_audio(chunks: list[np.ndarray], sample_rate: int, pause_ms: int = 250,
               crossfade_ms: int = 30) -> np.ndarray:
    """Join clips with a short crossfade and a pause between them.

    With a pause, each clip fades out into the silence and the next fades in
    (no clicks). With ``pause_ms=0`` neighbouring clips overlap by the
    crossfade length.
    """
    chunks = [np.asarray(c, dtype=np.float32).reshape(-1) for c in chunks if c is not None and len(c)]
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    if len(chunks) == 1:
        return chunks[0]
    fade = max(1, int(sample_rate * crossfade_ms / 1000))
    pause = int(sample_rate * max(0, pause_ms) / 1000)

    def faded(clip: np.ndarray, fade_in: bool, fade_out: bool) -> np.ndarray:
        clip = clip.copy()
        n = min(fade, len(clip) // 2)
        if n > 0:
            ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
            if fade_in:
                clip[:n] *= ramp
            if fade_out:
                clip[-n:] *= ramp[::-1]
        return clip

    out = faded(chunks[0], False, True)
    for i, clip in enumerate(chunks[1:], start=1):
        clip = faded(clip, True, i < len(chunks) - 1)
        if pause > 0:
            out = np.concatenate([out, np.zeros(pause, dtype=np.float32), clip])
        else:
            n = min(fade, len(out), len(clip))
            out[-n:] += clip[:n]                     # overlap-add crossfade
            out = np.concatenate([out, clip[n:]])
    return out
