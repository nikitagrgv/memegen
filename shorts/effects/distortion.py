"""The picture is bent, stretched or sucked away."""
import math

import cv2
import numpy as np

from shorts.effects.base import clamp, darken, group, hump, mix, remap, smooth, warp, whiten

effect = group("Distortion")


@effect("Flush", "slide", 1.4)
def flush(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        img, twist = (a, smooth(2 * t)) if t < 0.5 else (b, smooth(2 - 2 * t))
        far = math.hypot(*img.shape[:2]) / 2

        def move(x, y):
            turn = way * twist * 9 * np.clip(1 - np.hypot(x, y) / far, 0, 1) ** 2
            cos, sin, grow = np.cos(turn), np.sin(turn), 1 + 1.5 * twist * twist
            return (x * cos - y * sin) * grow, (x * sin + y * cos) * grow
        return remap(img, move)
    return draw


@effect("Dream waves", "wobble", 1.8)
def waves(rng):
    phase = rng.uniform(0, 2 * math.pi)

    def draw(a, b, t):
        h, w = a.shape[:2]
        return remap(mix(a, b, smooth(clamp((t - 0.25) / 0.5))),
                     lambda x, y: (x + hump(t) * w * 0.07 * np.sin(y / h * 22 + phase + t * 14), y))
    return draw


@effect("Water drop", "drop", 1.7)
def ripple(rng):
    cx, cy = rng.uniform(-0.2, 0.2), rng.uniform(-0.2, 0.2)

    def draw(a, b, t):
        h, w = a.shape[:2]

        def move(x, y):
            dx, dy = x - cx * w, y - cy * h
            far = np.hypot(dx, dy) + 1e-3
            behind = t * 1.5 * h - far  # how far the front of the wave has gone past it
            push = np.sin(behind / (0.05 * w)) * np.exp(-np.maximum(behind, 0) / (0.7 * w)) * (behind > 0) * np.minimum(behind / (0.06 * w), 1)
            push *= 0.055 * w * (1 - t) ** 0.7
            return x + dx / far * push, y + dy / far * push
        return remap(mix(a, b, smooth(clamp((t - 0.15) / 0.55))), move)
    return draw


@effect("Balloon", "balloon", 1.7)
def balloon(rng):
    def draw(a, b, t):
        h, w = a.shape[:2]
        if t < 0.65:  # blown up, more and more, and shaking at the end
            p = t / 0.65
            size = 0.62 * w * (1 + 0.6 * p)
            shake = 0.012 * w * p ** 4 * math.sin(t * 160)

            def move(x, y):
                far = np.hypot(x, y) / size
                pull = 1 - 0.8 * p * p * np.maximum(1 - far * far, 0)  # up to 5 times bigger in the middle
                return x * pull + shake, y * pull
            return remap(a, move)
        left = (1 - t) / 0.35  # it has burst
        return whiten(warp(b, 1 + 0.25 * left ** 3 * math.cos(left * 9)), 0.8 * left ** 6)
    return draw


@effect("Black hole", "slide", 1.7)
def black_hole(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        p = t ** 2

        def move(x, y):
            far = np.hypot(x, y) / (h / 2)
            grow = 1 + 9 * p * p / (far + 0.12) + 3 * p
            turn = way * 5 * p / (far + 0.35)
            cos, sin = np.cos(turn), np.sin(turn)
            return (x * cos - y * sin) * grow, (x * sin + y * cos) * grow
        under = darken(warp(b, 1.3 - 0.3 * smooth(t)), smooth(clamp(t * 1.4 - 0.3)))
        there = remap(np.full((h, w), 255, np.uint8), move, cv2.BORDER_CONSTANT)
        out = under.copy()
        cv2.copyTo(remap(a, move, cv2.BORDER_CONSTANT), np.uint8(there > 200) * 255, out)
        return out
    return draw


@effect("Kaleidoscope", "wobble", 1.8)
def kaleidoscope(rng):
    way, sectors = rng.choice((1, -1)), rng.choice((3, 4, 5))

    def draw(a, b, t):
        strength = smooth(clamp(1.5 * hump(t)))

        def move(x, y):
            sector, angle = math.pi / sectors, np.arctan2(y, x) + way * t * 4
            angle = np.abs(np.mod(angle, 2 * sector) - sector) + t * 3
            far = np.hypot(x, y) * 0.75
            return x + (far * np.cos(angle) - x) * strength, y + (far * np.sin(angle) - y) * strength
        return remap(mix(a, b, clamp((t - 0.4) / 0.2)), move)
    return draw


@effect("Stretched pixels", "zap", 1.3)
def stretch(rng):
    axis, way = rng.choice((0, 1)), rng.choice((1, -1))

    def streaks(img, p):  # the part of the picture past the line at p is just that line, stretched
        size = img.shape[axis]
        k = min(size - 1, max(0, round(p * size)))
        k = k if way > 0 else size - 1 - k
        out, line = img.copy(), img[k:k + 1] if axis == 0 else img[:, k:k + 1]
        part = np.s_[k:] if way > 0 else np.s_[:k + 1]
        if axis == 0:
            out[part] = line
        else:
            out[:, part] = line
        return out

    def draw(a, b, t):
        if t < 0.42:
            return streaks(a, 1 - 0.7 * smooth(t / 0.42))  # not to the very edge: there's only the background there
        if t > 0.58:
            return streaks(b, 0.3 + 0.7 * smooth((t - 0.58) / 0.42))
        return mix(streaks(a, 0.3), streaks(b, 0.3), (t - 0.42) / 0.16)
    return draw
