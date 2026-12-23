"""The sounds of the transitions (effects/), made of noise and tones: nothing to download.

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


def _hit(n, at: float, rng, freq: float = 35, rattle: float = 0.1) -> np.ndarray:
    """A boom that begins at this share of the time."""
    out, start = np.zeros(n), min(n - 1, round(at * n))
    seconds = np.arange(n - start) / RATE
    out[start:] = _tone(freq + 130 * np.exp(-seconds * 18)) * np.exp(-seconds * 9) + rattle * rng.standard_normal(n - start) * np.exp(-seconds * 45)
    return out


def _plop(n, at: float, low: float, high: float, seconds: float = 0.07) -> np.ndarray:
    """A bubble: a short tone that goes from low to high."""
    out, start = np.zeros(n), min(n - 1, round(at * n))
    t = np.arange(min(n - start, round(seconds * RATE))) / (seconds * RATE)
    out[start:start + len(t)] = _tone(low * (high / low) ** t) * np.sin(np.pi * np.sqrt(t)) if len(t) else 0
    return out


def _thud(n, t, rng):
    return _hit(n, 0.42, rng) + 0.25 * _whoosh(n, t, rng) * (t < 0.45) + 0.3 * _hit(n, 0.72, rng)


def _heartbeat(n, t, rng):
    return _hit(n, 0.05, rng, 45, 0) * 0.6 + _hit(n, 0.36, rng, 45, 0) + _hit(n, 0.62, rng) * 1.2


def _pop(n, t, rng):
    return _plop(n, 0.02, 300, 1300) + 0.25 * _whoosh(n, t, rng)


def _pops(n, t, rng):
    return sum(_plop(n, at, f, 3 * f, 0.045) for at, f in zip(np.sort(rng.uniform(0, 0.85, 16)), rng.uniform(250, 800, 16)))


def _balloon(n, t, rng):
    """Being blown up with a squeak, then the burst (at 0.65, as in the picture)."""
    squeak = _tone(260 + 900 * (t / 0.65) ** 2 + 60 * np.sin(2 * np.pi * 9 * t)) * (t < 0.65) * (0.15 + 0.35 * t)
    burst = rng.standard_normal(n) * np.exp(-np.maximum(t - 0.65, 0) * n / RATE * 28) * (t >= 0.65)
    return squeak + 0.6 * burst


def _drop(n, t, rng):
    return _plop(n, 0.02, 420, 1500, 0.09) + 0.45 * _plop(n, 0.3, 520, 1700, 0.08) + 0.2 * _plop(n, 0.55, 600, 1900, 0.07)


def _glass(n, t, rng):
    seconds = np.arange(n) / RATE
    late = np.maximum(seconds - 0.12 * n / RATE, 0)  # when the pieces begin to fall
    out = 0.5 * rng.standard_normal(n) * np.exp(-late * 16) * (t > 0.12) + 0.2 * rng.standard_normal(n) * np.exp(-seconds * 60)
    for at, f in zip(0.12 + 0.75 * rng.random(26) ** 1.6, rng.uniform(2500, 9000, 26)):  # tinkling
        start = round(at * n)
        own = np.arange(n - start) / RATE
        out[start:] += rng.uniform(0.1, 0.35) * np.sin(2 * np.pi * f * own) * np.exp(-own * rng.uniform(20, 60))
    return out


def _slash(n, t, rng):
    seconds = np.arange(n) / RATE
    ring = sum(np.sin(2 * np.pi * f * seconds) for f in (2350, 3720, 5210, 6890)) * np.exp(-seconds * 7) * np.minimum(seconds * 60, 1)
    return _noise(n, rng, lambda t: 1500 + 9000 * min(1, t * 5), 0.5) * np.exp(-((t - 0.1) / 0.07) ** 2) * 6 + 0.12 * ring + 0.5 * _whoosh(n, t, rng) * t


def _static(n, t, rng):
    crackle = np.repeat(rng.uniform(0.6, 1, n // 400 + 1), 400)[:n]
    return rng.standard_normal(n) * crackle * np.sqrt(np.sin(np.pi * t)) * 0.3


def _rewind(n, t, rng):
    """A tape wound back: squeaky voices, fast."""
    wobble = np.repeat(rng.uniform(700, 2600, n // 1300 + 1), 1300)[:n]
    voice = _tone(np.convolve(wobble, np.ones(300) / 300, "same") * (0.6 + 0.8 * t)) * (0.5 + 0.5 * np.sin(2 * np.pi * 31 * np.arange(n) / RATE))
    return (voice + 0.12 * rng.standard_normal(n)) * np.sqrt(np.sin(np.pi * t))


def _slots(n, t, rng):
    """Clicks, slower and slower."""
    out, at, step = np.zeros(n), 0.0, 0.035
    while at * RATE < n:
        start = round(at * RATE)
        own = np.arange(min(n - start, 900)) / RATE
        out[start:start + len(own)] += (np.sin(2 * np.pi * 1900 * own) + 0.6 * rng.standard_normal(len(own))) * np.exp(-own * 420)
        at, step = at + step, step * 1.07
    return out


def _splat(n, t, rng):
    out = np.zeros(n)
    for at, size in ((0.0, 0.8), (0.1, 0.5), (0.22, 0.7), (0.38, 1.0), (0.5, 0.6), (0.7, 1.0)):
        start = round(at * n)
        own = np.arange(n - start) / RATE
        out[start:] += size * np.exp(-own * 30) * (np.convolve(rng.standard_normal(n - start), np.ones(24) / 5, "same") + _tone(90 + 260 * np.exp(-own * 30)))
    return out


def _creak(n, t, rng):
    """A rusty hinge: clicks so close to each other that they're a tone."""
    f = 55 + 60 * np.sin(np.pi * t) + 25 * np.sin(2 * np.pi * 3.3 * t + rng.uniform(0, 6))
    clicks = np.mod(np.cumsum(f) / RATE, 1) ** 9
    ring = np.sin(2 * np.pi * 640 * np.arange(n) / RATE) + 0.6 * np.sin(2 * np.pi * 1130 * np.arange(n) / RATE)
    return clicks * ring * np.sin(np.pi * t) ** 0.6


SOUNDS = {"whoosh": _whoosh, "boom": _boom, "glitch": _glitch, "boing": _boing, "slide": _slide, "zap": _zap, "wobble": _wobble,
          "rip": _rip, "thud": _thud, "heartbeat": _heartbeat, "pop": _pop, "pops": _pops, "balloon": _balloon, "drop": _drop,
          "glass": _glass, "slash": _slash, "static": _static, "rewind": _rewind, "slots": _slots, "splat": _splat, "creak": _creak}
