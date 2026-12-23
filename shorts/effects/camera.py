"""The camera, or the whole picture, moves."""
import math

import cv2
import numpy as np

from shorts.effects.base import bounce, darken, group, hump, mix, over, remap, smear, smooth, warp, whiten

effect = group("Camera moves")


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
        return warp(img, scale) if blur < 0.01 else smear(img, [(scale * (1 + blur * k / 7), 0) for k in range(8)])
    return draw


@effect("Spin")
def spin(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        img, left = (a, 2 * t) if t < 0.5 else (b, 2 * t - 2)  # 0 → 1 of a's way, then -1 → 0 of b's
        angle, blur = way * 180 * abs(left) ** 2.5 * (1 if left > 0 else -1), 26 * abs(left) ** 2
        scale = 1 + 0.5 * abs(left) ** 2
        return warp(img, scale, angle) if blur < 0.5 else smear(img, [(scale, angle + blur * k / 9) for k in range(10)])
    return draw


@effect("Camera flash", "boom")
def flash(rng):
    def draw(a, b, t):
        if t < 0.25:
            return whiten(a, (t / 0.25) ** 2)
        left = (1 - t) / 0.75
        return whiten(warp(b, 1 + 0.12 * left ** 2), left ** 2)
    return draw


@effect("Earthquake", "boom")
def shake(rng):
    def draw(a, b, t):
        amount, w = hump(t), a.shape[1]
        img = a if t < 0.45 else b
        if amount < 0.02:
            return img
        dx, dy = (rng.uniform(-1, 1) * amount * w * 0.09 for _ in range(2))
        out = warp(img, 1 + 0.2 * amount, rng.uniform(-6, 6) * amount, dx, dy)
        k = 1 + round(amount * w * 0.03)
        return cv2.blur(out, (k, k // 3 + 1))
    return draw


@effect("Drop and bounce", "boing", 1.6)
def drop(rng):
    way = rng.choice((1, -1))  # from the top, sometimes from the bottom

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


@effect("Yeet", "slide", 1.3)
def yeet(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        p = t ** 1.6
        under = warp(b, 1.25 - 0.25 * smooth(t))
        return under if t >= 1 else over(under, a, max(0.02, 1 - p), way * 720 * p, way * w * 0.75 * p, -h * 0.55 * math.sin(p * 2.4))
    return draw


def _side_by_side(a, b, axis: int, way: int):
    """→ (a long picture of a, then b, mirrored a bit further at both ends; at(p): where the frame is in it, at a at p = 0 and
    at b at p = 1)."""
    size = a.shape[axis]
    more = size // 4
    first, second = (a, b) if way > 0 else (b, a)
    cut = lambda img, i, j: img[i:j] if axis == 0 else img[:, i:j]
    long = np.concatenate((np.flip(cut(first, 0, more), axis), first, second, np.flip(cut(second, size - more, size), axis)), axis)
    return long, lambda p: more + (p if way > 0 else 1 - p) * size


@effect("Slingshot", "whoosh", 1.4)
def slingshot(rng):
    axis, way = rng.choice((0, 1)), rng.choice((1, -1))

    def draw(a, b, t):
        size = a.shape[axis]
        # pulled back slowly, then let go
        p = -0.16 * smooth(t / 0.5) if t < 0.5 else -0.16 + 1.16 * (1 - (1 - (t - 0.5) / 0.5) ** 3)
        long, at = _side_by_side(a, b, axis, way)
        x = round(at(p))
        out = long[x:x + size] if axis == 0 else long[:, x:x + size]
        k = round(size * 0.14 * (1 - (t - 0.5) / 0.5) ** 2) if t > 0.5 else 0
        return cv2.blur(out, (1, k) if axis == 0 else (k, 1)) if k > 1 else out.copy()
    return draw


@effect("Jelly", "boing", 1.7)
def jelly(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        long, at = _side_by_side(a, b, 1, way)
        # every row is a spring of its own; those in the middle go first
        late = np.linspace(-1, 1, h, dtype=np.float32) ** 2
        own = np.clip(t * 1.3 - late * 0.3, 0, 1) ** 1.4
        p = 1 - np.cos(own * math.pi * 3.5) * np.exp(-5.5 * own)
        x = np.arange(w, dtype=np.float32)[None, :] + at(p)[:, None].astype(np.float32)
        return cv2.remap(long, x, np.repeat(np.arange(h, dtype=np.float32)[:, None], w, 1), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return draw


@effect("Heartbeat", "heartbeat", 1.8)
def heartbeat(rng):
    def draw(a, b, t):
        if t < 0.62:  # two beats, each stronger
            beat = 0.12 * hump(t / 0.25) if t < 0.25 else 0.25 * hump((t - 0.31) / 0.25) if 0.31 < t < 0.56 else 0
            return smear(a, [(1 + beat * k / 4, 0) for k in range(5)]) if beat > 0.02 else a
        left = 1 - (t - 0.62) / 0.38
        return smear(b, [(1 + left ** 3 * (0.5 + 0.12 * k), 0) for k in range(6)]) if left > 0.2 else b
    return draw


@effect("Stamp", "thud", 1.3)
def stamp(rng):
    angle = rng.choice((1, -1)) * rng.uniform(8, 20)

    def draw(a, b, t):
        if t < 0.5:
            p = t / 0.5
            return mix(a, warp(b, 2.6 - 1.6 * p ** 2, angle * (1 - p)), p ** 2)
        left = (1 - t) / 0.5  # it has landed: everything shakes
        push = left ** 3 * a.shape[1] * 0.05
        return warp(b, 1 + 0.1 * left ** 3, 0, push * math.sin(t * 90), push * math.cos(t * 70))
    return draw


@effect("Newspaper", "slide", 1.5)
def newspaper(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        p = min(1, t / 0.9)
        return over(darken(a, 1 - 0.6 * p), b, max(0.01, p ** 1.7), way * 1080 * (1 - p) ** 1.5) if p < 1 else b
    return draw
