"""The transitions from one meme of a video to the next. They're drawn here, frame by frame: nothing to download.

    draw = EFFECTS["spin"].make(random.Random())
    frame = draw(a, b, 0.3)     # 30% of the way from picture a to picture b

a and b are whole frames (BGR arrays of the same size), without the caption, which stays in place. draw() is called with
t rising from 0 to 1, never changes a or b, and gives a at 0 and b at 1. What's random in an effect (the direction of a
whip, the shape of a tear) is chosen by make(), so every use of it looks a bit different.

To add one: a function that takes the rng and returns draw(), with @effect.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable
from typing import NamedTuple

import cv2
import numpy as np

Draw = Callable[[np.ndarray, np.ndarray, float], np.ndarray]


class Effect(NamedTuple):
    label: str
    make: Callable[[random.Random], Draw]
    sound: str      # what it sounds like, see sfx.py
    stretch: float  # how long it takes, as a share of the length set for the transitions


EFFECTS: dict[str, Effect] = {}


def effect(label: str, sound: str = "whoosh", stretch: float = 1.0):
    def add(make):
        EFFECTS[make.__name__] = Effect(label, make, sound, stretch)
        return make
    return add


# ---------------------------------------------------------------- helpers

def smooth(t: float) -> float:
    """0 → 1, slow at both ends."""
    return t * t * t * (t * (6 * t - 15) + 10)


def hump(t: float) -> float:
    """0 → 1 → 0, the top in the middle."""
    return math.sin(math.pi * min(max(t, 0.0), 1.0))


def _matrix(img, scale=1.0, angle=0.0, dx=0.0, dy=0.0) -> np.ndarray:
    """Scaled and turned (degrees) around the picture's center, then moved."""
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, scale)
    m[:, 2] += dx, dy
    return m


def _warp(img, *args, border=cv2.BORDER_REFLECT_101, **kw) -> np.ndarray:
    return cv2.warpAffine(img, _matrix(img, *args, **kw), img.shape[1::-1], borderMode=border)


def _over(under, img, *args, **kw) -> np.ndarray:
    """img, transformed, on top of a copy of under."""
    return cv2.warpAffine(img, _matrix(img, *args, **kw), img.shape[1::-1], dst=under.copy(), borderMode=cv2.BORDER_TRANSPARENT)


def _smear(img, moves: list[tuple[float, float]]) -> np.ndarray:
    """Motion blur: the average of the picture at each of these (scale, angle). At half the size, as it's a blur anyway."""
    h, w = img.shape[:2]
    small = cv2.resize(img, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
    total = np.zeros(small.shape, np.float32)
    for scale, angle in moves:
        cv2.accumulate(_warp(small, scale, angle), total)
    return cv2.resize(cv2.convertScaleAbs(total, alpha=1 / len(moves)), (w, h), interpolation=cv2.INTER_LINEAR)


def _white(img, amount: float) -> np.ndarray:
    return cv2.convertScaleAbs(img, alpha=1 - amount, beta=255 * amount) if amount > 0 else img


def _grid(shape) -> tuple[np.ndarray, np.ndarray]:
    h, w = shape[:2]
    return np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))


# ---------------------------------------------------------------- the effects

@effect("Whip pan")
def whip(rng):
    dx, dy = rng.choice([(1, 0), (-1, 0), (0, 1), (0, -1)])

    def draw(a, b, t):
        h, w = a.shape[:2]
        size = w if dx else h
        off = round(smooth(t) * size)
        first, second, cut = (a, b, off) if dx + dy > 0 else (b, a, size - off)
        if dx:
            out = np.hstack((first[:, cut:], second[:, :cut]))
        else:
            out = np.vstack((first[cut:], second[:cut]))
        k = int(hump(t) ** 2 * size * 0.12)
        return cv2.blur(out, (k, 1) if dx else (1, k)) if k > 1 else out
    return draw


@effect("Zoom through")
def zoom(rng):
    def draw(a, b, t):
        img, scale, speed = (a, 1 + 20 * t ** 3, 2 * t) if t < 0.5 else (b, 1 - 0.65 * (2 - 2 * t) ** 3, 2 - 2 * t)
        blur = 0.22 * speed ** 2
        return _warp(img, scale) if blur < 0.01 else _smear(img, [(scale * (1 + blur * k / 7), 0) for k in range(8)])
    return draw


@effect("Spin")
def spin(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        img, left = (a, 2 * t) if t < 0.5 else (b, 2 * t - 2)  # 0 → 1 of a's way, then -1 → 0 of b's
        angle, blur = way * 180 * abs(left) ** 2.5 * (1 if left > 0 else -1), 26 * abs(left) ** 2
        scale = 1 + 0.5 * abs(left) ** 2
        return _warp(img, scale, angle) if blur < 0.5 else _smear(img, [(scale, angle + blur * k / 9) for k in range(10)])
    return draw


@effect("Glitch", "glitch")
def glitch(rng):
    def draw(a, b, t):
        amount = hump(t)
        img = b if t + rng.uniform(-0.25, 0.25) * amount > 0.5 else a
        if amount < 0.02:
            return img
        h, w = img.shape[:2]
        shift = round(rng.uniform(0.3, 1) * amount * w * 0.07)
        out = img.copy()
        out[:, :, 0], out[:, :, 2] = np.roll(img[:, :, 0], shift, 1), np.roll(img[:, :, 2], -shift, 1)
        for _ in range(round(12 * amount)):
            y, n = rng.randrange(h), round(rng.uniform(0.01, 0.09) * h)
            out[y:y + n] = np.roll(out[y:y + n], round(rng.uniform(-0.35, 0.35) * amount * w), 1)
        if rng.random() < 0.3 * amount:
            y, n = rng.randrange(h), round(rng.uniform(0.02, 0.12) * h)
            out[y:y + n] = 255 - out[y:y + n]
        return out
    return draw


@effect("Camera flash", "boom")
def flash(rng):
    def draw(a, b, t):
        if t < 0.25:
            return _white(a, (t / 0.25) ** 2)
        left = (1 - t) / 0.75
        return _white(_warp(b, 1 + 0.12 * left ** 2), left ** 2)
    return draw


@effect("Earthquake", "boom")
def shake(rng):
    def draw(a, b, t):
        amount, w = hump(t), a.shape[1]
        img = a if t < 0.45 else b
        if amount < 0.02:
            return img
        dx, dy = (rng.uniform(-1, 1) * amount * w * 0.09 for _ in range(2))
        out = _warp(img, 1 + 0.2 * amount, rng.uniform(-6, 6) * amount, dx, dy)
        k = 1 + round(amount * w * 0.03)
        return cv2.blur(out, (k, k // 3 + 1))
    return draw


@effect("Drop and bounce", "boing", 1.6)
def drop(rng):
    way = rng.choice((1, -1))  # from the top, sometimes from the bottom

    def bounce(t):
        for end, start, floor in ((1, 0, 0), (2, 1.5, 0.75), (2.5, 2.25, 0.9375), (2.75, 2.625, 0.984375)):
            if t < end / 2.75:
                return 7.5625 * (t - start / 2.75) ** 2 + floor
        return 1.0

    def draw(a, b, t):
        h = a.shape[0]
        gone = round((1 - bounce(t)) * h)  # how much of b isn't in yet
        out = cv2.convertScaleAbs(a, alpha=1 - 0.5 * t)
        if way > 0:
            out[:h - gone] = b[gone:]
        else:
            out[gone:] = b[:h - gone]
        return out
    return draw


@effect("Flush", "slide", 1.4)
def flush(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        img, twist = (a, smooth(2 * t)) if t < 0.5 else (b, smooth(2 - 2 * t))
        if twist < 0.002:
            return img
        h, w = img.shape[:2]
        x, y = _grid((h // 8, w // 8))  # the map is smooth: a small one, scaled up, does
        x, y = (x + 0.5) * 8 - w / 2, (y + 0.5) * 8 - h / 2
        far = np.clip(1 - np.hypot(x, y) / math.hypot(w / 2, h / 2), 0, 1)
        turn = way * twist * 9 * far * far
        cos, sin, grow = np.cos(turn), np.sin(turn), 1 + 1.5 * twist * twist
        mx, my = (cv2.resize(m.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
                  for m in ((x * cos - y * sin) * grow + w / 2, (x * sin + y * cos) * grow + h / 2))
        return cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
    return draw


@effect("Pixelate", "glitch")
def pixelate(rng):
    def draw(a, b, t):
        img, (h, w) = a if t < 0.5 else b, a.shape[:2]
        n = 1 + hump(t) ** 2 * w / 9  # the size of a pixel
        if n < 2:
            return img
        small = cv2.resize(img, (max(1, round(w / n)), max(1, round(h / n))), interpolation=cv2.INTER_AREA)
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    return draw


@effect("TV off", "zap", 1.2)
def tv(rng):
    def draw(a, b, t):
        img, open_ = (a, 1 - 2 * t) if t < 0.5 else (b, 2 * t - 1)
        h, w = img.shape[:2]
        # first the height goes, down to a line; then the line's width
        sy, sx = max(0.004, min(1, (open_ - 0.3) / 0.7) ** 2 if open_ > 0.3 else 0), min(1.0, max(0.01, open_ / 0.3))
        nh, nw = max(2, round(h * sy)), max(2, round(w * sx))
        out = np.zeros_like(img)
        y, x = (h - nh) // 2, (w - nw) // 2
        out[y:y + nh, x:x + nw] = _white(cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA), 0.85 * (1 - sy) ** 3)
        return out
    return draw


@effect("Cartoon circle", "slide", 1.6)
def iris(rng):
    def draw(a, b, t):
        img, open_ = (a, 1 - t / 0.45) if t < 0.45 else (b, (t - 0.55) / 0.45)
        h, w = img.shape[:2]
        r = round(max(0.0, open_) ** 1.5 * (math.hypot(w, h) / 2 + 2))
        out = np.zeros_like(img)
        if r:
            mask = cv2.circle(np.zeros((h, w), np.uint8), (w // 2, h // 2), r, 255, -1)
            cv2.copyTo(img, mask, out)
        return out
    return draw


@effect("Dream waves", "wobble", 1.8)
def waves(rng):
    phase = rng.uniform(0, 2 * math.pi)

    def draw(a, b, t):
        h, w = a.shape[:2]
        mix = smooth(min(1, max(0, (t - 0.25) / 0.5)))
        img = a if mix == 0 else b if mix == 1 else cv2.addWeighted(a, 1 - mix, b, mix, 0)
        x, y = _grid(img.shape)
        rows = np.arange(h, dtype=np.float32)[:, None] / h
        x += hump(t) * w * 0.07 * np.sin(rows * 22 + phase + t * 14)
        return cv2.remap(img, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
    return draw


@effect("Card flip")
def flip(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        p = smooth(t)
        img, angle = (a, p * math.pi) if p < 0.5 else (b, (p - 1) * math.pi)
        h, w = img.shape[:2]
        half, tilt = w / 2 * math.cos(angle), 0.16 * h * math.sin(angle) * way
        if half < 1:
            return np.zeros_like(img)
        zoom_ = 1 - 0.15 * abs(math.sin(angle))
        half *= zoom_
        top = h / 2 * zoom_
        corners = np.float32([[w / 2 - half, h / 2 - top - tilt], [w / 2 + half, h / 2 - top + tilt],
                              [w / 2 + half, h / 2 + top - tilt], [w / 2 - half, h / 2 + top + tilt]])
        m = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), corners)
        return cv2.warpPerspective(img, m, (w, h))
    return draw


@effect("Torn paper", "rip", 1.4)
def tear(rng):
    points = [(rng.uniform(-0.06, 0.06), k / 26) for k in range(27)]  # the tear, top to bottom, off the middle
    slant = rng.uniform(-0.2, 0.2)

    def draw(a, b, t):
        if t <= 0:
            return a
        h, w = a.shape[:2]
        p, out = t * t, b.copy()
        for side in (-1, 1):
            for edge, img in ((0.012, np.full_like(a, 245)), (0.0, a)):  # white paper sticks out from under the picture
                line = [(round((0.5 + x + slant * (y - 0.5) - side * edge) * w), round(y * h)) for x, y in points]
                corners = [(side * 3 * w + w // 2, h), (side * 3 * w + w // 2, 0)]
                mask = cv2.fillPoly(np.zeros((h, w), np.uint8), [np.int32(line + corners)], 255)
                m = _matrix(a, 1, -side * 22 * p, side * p * w * 1.15, p * h * 0.12)
                cv2.copyTo(cv2.warpAffine(img, m, (w, h)), cv2.warpAffine(mask, m, (w, h), flags=cv2.INTER_NEAREST), out)
        return out if t < 1 else b
    return draw


@effect("Yeet", "slide", 1.3)
def yeet(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        p = t ** 1.6
        under = _warp(b, 1.25 - 0.25 * smooth(t))
        return under if t >= 1 else _over(under, a, max(0.02, 1 - p), way * 720 * p, way * w * 0.75 * p, -h * 0.55 * math.sin(p * 2.4))
    return draw
