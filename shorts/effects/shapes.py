"""The next picture shows through a shape that grows."""
import functools
import math

import cv2
import numpy as np

from shorts.effects.base import clamp, darken, group, hump, smooth

effect = group("Shapes")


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


def _through(under, img, polygon_or_mask) -> np.ndarray:
    """img where the mask is, or inside the polygon (points in pixels); else under."""
    mask = polygon_or_mask
    if mask.ndim == 2 and mask.shape[1] == 2:
        mask = cv2.fillPoly(np.zeros(under.shape[:2], np.uint8), [np.int32(np.round(mask))], 255)
    out = under.copy()
    cv2.copyTo(img if isinstance(img, np.ndarray) else np.full_like(under, img), mask, out)
    return out


def _grow(points: np.ndarray, inside: float, color, turning: float = 0.0):
    """draw() of a shape (points around (0, 0)) that grows until its inner circle, of this radius, covers the frame."""
    def draw(a, b, t):
        h, w = a.shape[:2]
        p = t * t * (0.35 + 0.65 * t) + 0.12 * hump(min(1, t * 2.2)) * (1 - t)  # pops up, then rushes at the viewer
        angle, full = math.radians(turning * (1 - t)), math.hypot(w, h) / 2 / inside * 1.02
        m = np.array([[math.cos(angle), math.sin(angle)], [-math.sin(angle), math.cos(angle)]])
        at = lambda r: points @ m * r + (w / 2, h / 2)
        r = p * full
        return _through(_through(a, color, at(r + 0.05 * w * min(1, p * 12))), b, at(r))
    return draw


@effect("Heart", "pop", 1.6)
def heart(rng):
    k = np.linspace(0, 2 * math.pi, 90, endpoint=False)
    points = np.stack((16 * np.sin(k) ** 3, -(13 * np.cos(k) - 5 * np.cos(2 * k) - 2 * np.cos(3 * k) - np.cos(4 * k)) - 2), 1) / 16
    return _grow(points, 0.5, (150, 80, 255))


@effect("Star", "slide", 1.6)
def star(rng):
    points = np.array([(r * math.sin(k * math.pi / 5), -r * math.cos(k * math.pi / 5)) for k in range(10) for r in [1 if k % 2 == 0 else 0.45]])
    return _grow(points, 0.36, (0, 215, 255), rng.choice((1, -1)) * 360)


@effect("Clock", "slots", 1.6)
def clock(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        center, far, p = (w // 2, h // 2), w + h, smooth(t)
        mask = cv2.ellipse(np.zeros((h, w), np.uint8), center, (far, far), -90, 0, way * 360 * p, 255, -1)
        out, angle = _through(a, b, mask), math.radians(way * 360 * p - 90)
        for k in (0, angle + math.pi / 2):  # both edges
            end = (round(center[0] + far * math.sin(k)), round(center[1] - far * math.cos(k)))
            cv2.line(out, center, end, (255, 255, 255), max(1, round(w * 0.012 * hump(p))), cv2.LINE_AA)
        return out
    return draw


@effect("Dots", "pops", 1.4)
def dots(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        step, mask = w / 9, np.zeros((h, w), np.uint8)
        for r in range(math.ceil(h / step) + 1):
            for c in range(10):
                p = clamp(t * 1.9 - 0.9 * ((r * step / h) if way > 0 else 1 - r * step / h))
                if p:
                    cv2.circle(mask, (round((c + r % 2 / 2) * step), round(r * step)), round(p * step * 0.78), 255, -1, cv2.LINE_AA)
        return _through(a, b, mask)
    return draw


@effect("Paint splat", "splat", 1.7)
def splat(rng):
    color = rng.choice([(60, 220, 60), (230, 60, 200), (0, 200, 255), (255, 150, 30), (80, 60, 255)])

    def blot(size):  # a blob with drops around it, each (x, y, radius)
        drops = [(0.0, 0.0, 1.0)]
        for _ in range(16):
            k, far = rng.uniform(0, 2 * math.pi), rng.uniform(0.85, 1.7)
            drops.append((far * math.cos(k), far * math.sin(k), rng.uniform(0.08, 0.42) / far))
        return [(x * size, y * size, r * size) for x, y, r in drops]

    def splats(start):  # (x, y, when, its drops); the last one covers everything
        few = [(rng.uniform(0, 1), rng.uniform(0, 1), start + 0.07 * i, blot(rng.uniform(0.16, 0.3))) for i in range(5)]
        return few + [(0.5, 0.5, start + 0.33, blot(1.15))]
    paint, picture = splats(0.0), splats(0.38)

    def draw(a, b, t):
        h, w = a.shape[:2]
        out = a
        for layer, img in ((paint, color), (picture, b)):
            mask = np.zeros((h, w), np.uint8)
            for x, y, start, drops in layer:
                p = 1 - (1 - clamp((t - start) / 0.2)) ** 3
                for dx, dy, r in drops if p else ():
                    cv2.circle(mask, (round(x * w + dx * p * h), round(y * h + dy * p * h)), round(r * p * h), 255, -1)
            out = _through(out, img, mask)
        return out
    return draw


@effect("Burning film", "static", 1.8)
def burn(rng):
    seeds, center = np.random.default_rng(rng.getrandbits(32)), (rng.uniform(0.2, 0.8), rng.uniform(0.2, 0.8))
    rough = [seeds.random((n * 2, n), np.float32) for n in (4, 9, 22)]

    @functools.lru_cache(1)
    def order(w, h):  # when each point burns, 0..1
        when = sum(k * cv2.resize(r, (w, h), interpolation=cv2.INTER_CUBIC) for k, r in zip((0.4, 0.25, 0.1), rough))
        x, y = np.meshgrid(np.linspace(0, w / h, w, dtype=np.float32), np.linspace(0, 1, h, dtype=np.float32))
        when = when + 0.9 * np.hypot(x - center[0] * w / h, y - center[1])  # it begins there
        return (when - when.min()) / (when.max() - when.min())

    def draw(a, b, t):
        h, w = a.shape[:2]
        ahead = order(w // 4, h // 4) - (t * 1.35 - 0.2)  # < 0: burnt; just over: on fire, then scorched
        glow, left = np.zeros((*ahead.shape, 3), np.float32), np.ones(ahead.shape, np.float32)  # what's added; what's left of the picture
        for color, below in (((10, 20, 40), 0.16), ((10, 70, 200), 0.075), ((40, 170, 255), 0.05), ((190, 245, 255), 0.022)):
            share = np.clip(1 - np.abs(ahead) / below, 0, 1) * 0.85
            glow = glow * (1 - share)[:, :, None] + share[:, :, None] * np.float32(color)
            left *= 1 - share
        full = lambda img: cv2.resize(img, (w, h), interpolation=cv2.INTER_LINEAR)
        out = _through(a, b, np.uint8(full(ahead) < 0) * 255)
        return cv2.add(cv2.multiply(out, cv2.merge([full(np.uint8(left * 255))] * 3), scale=1 / 255), full(np.uint8(glow)))
    return draw


@effect("Theatre curtain", "slide", 2.2)
def curtain(rng):
    def draw(a, b, t):
        h, w = a.shape[:2]
        img, closed = (a, smooth(clamp(t / 0.45))) if t < 0.5 else (b, smooth(clamp((1 - t) / 0.45)))
        width = round(closed * (w / 2 + 2))
        if width < 2:
            return img
        x = np.linspace(0, 1, w // 2, dtype=np.float32)
        folds = 0.55 + 0.35 * np.sin(x * 2 * math.pi * 7) + 0.1 * np.sin(x * 2 * math.pi * 17)  # denser as it's drawn aside
        cloth = np.uint8(np.clip(folds[None, :, None] * (45, 25, 200), 0, 255))
        cloth = np.repeat(cv2.resize(cloth, (width, 1), interpolation=cv2.INTER_AREA), h, 0)
        hem = round(h * 0.03)
        cloth[-3 * hem:-2 * hem] = np.uint8(np.clip(cloth[-3 * hem:-2 * hem].astype(int) + (20, 170, 60), 0, 255))
        out = darken(img, 1 - 0.5 * closed).copy()
        out[:, :width], out[:, w - width:] = cloth, cloth[:, ::-1]
        return out
    return draw
