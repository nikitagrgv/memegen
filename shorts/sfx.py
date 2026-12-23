"""The sounds of the transitions (effects.py), made of noise and tones: nothing to download.

    samples = make("whoosh", 0.5)   # half a second, mono, -1..1, at RATE
"""
from __future__ import annotations

import numpy as np

RATE = 44100


def make(name: str, seconds: float, seed: int | None = None) -> np.ndarray:
    n = max(1, round(seconds * RATE))
    out = SOUNDS[name](n, np.linspace(0, 1, n, endpoint=False), np.random.default_rng(seed))
    ends = min(n // 2, RATE // 200)  # no clicks at the ends
    out[:ends] *= np.linspace(0, 1, ends)
    out[n - ends:] *= np.linspace(1, 0, ends)
    return (out / max(1e-9, np.abs(out).max())).astype(np.float32)


def _noise(n: int, rng, center, width: float = 0.6) -> np.ndarray:
    """Noise around a frequency that changes: center(t) in Hz, t from 0 to 1. Filtered in short overlapping pieces."""
    size, step = 1024, 512
    window, freqs = np.hanning(size + 1)[:-1], np.fft.rfftfreq(size, 1 / RATE)
    out = np.zeros(n + 2 * size)
    for start in range(0, n + step, step):
        f = center(min(1, start / n))
        gain = np.exp(-(np.log2(np.maximum(freqs, 1) / f) / width) ** 2)
        out[start:start + size] += window * np.fft.irfft(np.fft.rfft(rng.standard_normal(size)) * gain, size)
    return out[step:step + n]


def _tone(freq: np.ndarray) -> np.ndarray:
    """A tone of this frequency at each sample."""
    return np.sin(2 * np.pi * np.cumsum(freq) / RATE)


def _whoosh(n, t, rng):
    return _noise(n, rng, lambda t: 250 + 2800 * np.sin(np.pi * t) ** 2) * np.sin(np.pi * t) ** 2


def _boom(n, t, rng):
    seconds = np.arange(n) / RATE
    return _tone(35 + 130 * np.exp(-seconds * 18)) * np.exp(-seconds * 7) + 0.1 * _noise(n, rng, lambda t: 900) * np.exp(-seconds * 40)


def _glitch(n, t, rng):
    out = np.zeros(n)
    at = 0
    while at < n:  # short beeps, buzzes and silences, one after another
        k = int(rng.uniform(0.015, 0.06) * RATE)
        piece = np.arange(k) / RATE
        kind = rng.integers(4 if at else 3)  # it doesn't start with a silence
        if kind == 0:
            sound = np.sign(np.sin(2 * np.pi * rng.uniform(100, 2500) * piece))
        elif kind == 1:
            sound = np.repeat(rng.uniform(-1, 1, k // 8 + 1), 8)[:k]
        elif kind == 2:
            sound = np.sign(np.sin(2 * np.pi * 60 * piece)) * np.sin(2 * np.pi * rng.uniform(800, 4000) * piece)
        else:
            sound = np.zeros(k)
        out[at:at + k] = sound[:n - at]
        at += k
    return out


def _boing(n, t, rng):
    seconds = np.arange(n) / RATE
    return _tone(190 + 120 * t + 90 * np.sin(2 * np.pi * 13 * seconds) * (1 - t)) * np.exp(-seconds * 3.5)


def _slide(n, t, rng):
    """A slide whistle, down and up again."""
    return _tone(1500 - 1000 * np.sin(np.pi * t) + 14 * np.sin(2 * np.pi * 6 * np.arange(n) / RATE)) * (0.35 + 0.65 * np.abs(2 * t - 1))


def _zap(n, t, rng):
    return _tone(60 + 7000 * np.exp(-t * 7)) * np.exp(-t * 3) + 0.4 * _noise(n, rng, lambda t: 5000 * (1 - t) + 200) * np.exp(-t * 5)


def _wobble(n, t, rng):
    """A harp-like run up, as when a dream begins."""
    out, notes = np.zeros(n), [262, 294, 330, 392, 440, 523, 587, 659, 784, 880, 1047, 1175]
    for i, f in enumerate(notes):
        start = round(i / len(notes) * n * 0.8)
        seconds = np.arange(n - start) / RATE
        out[start:] += np.sin(2 * np.pi * f * seconds) * np.exp(-seconds * 7)
    return out


def _rip(n, t, rng):
    crackle = np.repeat(rng.uniform(0.2, 1, n // 300 + 1) ** 2, 300)[:n]
    return _noise(n, rng, lambda t: 2500 + 2500 * t, 0.9) * crackle * np.sin(np.pi * np.sqrt(t))


SOUNDS = {"whoosh": _whoosh, "boom": _boom, "glitch": _glitch, "boing": _boing, "slide": _slide, "zap": _zap,
          "wobble": _wobble, "rip": _rip}
