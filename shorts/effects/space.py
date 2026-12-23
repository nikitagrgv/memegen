"""Planes and boxes in space, see put() in base.py."""
import math

import numpy as np

from shorts.effects.base import bounce, clamp, darken, group, hump, put, rect, smooth, tiles, turn, warp

effect = group("3D")


@effect("Card flip")
def flip(rng):
    axis, way = rng.choice("xy"), rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        p, out = smooth(t), np.zeros_like(a)
        img, angle = (a, 180 * p) if p < 0.5 else (b, 180 * p - 180)
        put(out, img, turn(rect(w, h, hump(p) * 0.5 * w), axis, way * angle, at=(0, 0, hump(p) * 0.5 * w)), 1 - 0.6 * hump(p))
        return out
    return draw


@effect("Cube", "whoosh", 1.4)
def cube(rng):
    axis, way = rng.choice("xy"), rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        p, out, size = smooth(t), np.zeros_like(a), w if axis == "y" else h
        for img, angle in ((a, 90 * p), (b, 90 * p - 90)):
            face = turn(rect(w, h, -size / 2), axis, way * angle) + (0, 0, size / 2 + hump(p) * 0.55 * size)
            put(out, img, face, 0.3 + 0.7 * math.cos(math.radians(angle)))
        return out
    return draw


@effect("Inside a cube", "whoosh", 1.4)
def room(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        p, out = smooth(t), np.zeros_like(a)
        for img, angle in ((a, 90 * p), (b, 90 * p - 90)):
            put(out, img, turn(rect(w, h, w / 2), "y", way * angle) - (0, 0, w / 2), 0.4 + 0.6 * math.cos(math.radians(angle)))
        return out
    return draw


@effect("Spinning box", "whoosh", 2.0)
def box(rng):
    way, tilt = rng.choice((1, -1)), rng.choice((1, -1)) * rng.uniform(14, 24)

    def draw(a, b, t):
        h, w = a.shape[:2]
        p, out = smooth(t), np.zeros_like(a)
        back = (0, 0, w / 2 + hump(p) * 1.3 * w)
        lid = np.full((8, 8, 3), 60, np.uint8)
        place = lambda face: turn(turn(face, "y", way * 450 * p), "x", tilt * hump(p)) + back
        for y in (-h / 2, h / 2):
            top = [(-w / 2, y, w / 2), (w / 2, y, w / 2), (w / 2, y, -w / 2), (-w / 2, y, -w / 2)]
            put(out, lid, place(np.array(top if y < 0 else top[::-1])))
        for k in range(4):  # a, b, a, b around it; it turns once and a quarter
            angle = 450 * p - 90 * k
            put(out, b if k % 2 else a, turn(turn(rect(w, h, -w / 2), "y", way * angle), "x", tilt * hump(p)) + back,
                0.35 + 0.65 * max(0, math.cos(math.radians(angle))))
        return out
    return draw


@effect("Doors", "creak", 1.5)
def doors(rng):
    def draw(a, b, t):
        h, w = a.shape[:2]
        p, half = smooth(t), w // 2
        out = darken(warp(b, 1.35 - 0.35 * p), 0.25 + 0.75 * p).copy()
        for side, img in ((-1, a[:, :half]), (1, a[:, half:])):
            put(out, img, turn(rect(half, h) + (side * w / 4, 0, 0), "y", side * 106 * p, at=(side * w / 2, 0, 0)), 1 - 0.7 * p)
        return out
    return draw


@effect("Trapdoor", "thud", 1.3)
def trapdoor(rng):
    side = rng.choice((1, -1))  # it falls to the bottom, or up to the ceiling

    def draw(a, b, t):
        h, w = a.shape[:2]
        p = bounce(t) if t < 0.9 else 1
        out = darken(warp(b, 1.2 - 0.2 * smooth(t)), 0.3 + 0.7 * smooth(t)).copy()
        put(out, a, turn(rect(w, h), "x", side * 92 * p, at=(0, side * h / 2, 0)), 1 - 0.6 * p)
        return out
    return draw


@effect("Swap", "whoosh", 1.5)
def swap(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        p, out = smooth(t), np.zeros_like(a)
        aside, deep = hump(p) * 0.62 * w, 1.1 * w
        cards = [(a, -way * aside, deep * p, 1 - 0.8 * p), (b, way * aside, deep * (1 - p), 0.2 + 0.8 * p)]
        for img, x, z, light in cards if p >= 0.5 else reversed(cards):  # the nearer one last; b comes to the front
            put(out, img, turn(rect(w, h), "y", 25 * x / w) + (x, 0, z), light)
        return out
    return draw


@effect("Accordion", "slide", 1.4)
def accordion(rng):
    way, n = rng.choice((1, -1)), 6

    def draw(a, b, t):
        h, w = a.shape[:2]
        p, out = smooth(t), np.zeros_like(a)
        first, second, share = (a, b, 1 - p) if way > 0 else (b, a, p)  # from left to right, and how wide the first is
        for img, left, part in ((first, 0, share), (second, share * w, 1 - share)):
            step, deep = part * w / n, math.sqrt(max(0, 1 - part * part)) * w / n
            for k, (_, _, x0, _, x1, _) in enumerate(tiles(a.shape, n, 1)):
                l, r = left + k * step - w / 2, left + (k + 1) * step - w / 2
                zl, zr = (0, deep) if k % 2 == 0 else (deep, 0)
                put(out, img[:, x0:x1], [(l, -h / 2, zl), (r, -h / 2, zr), (r, h / 2, zr), (l, h / 2, zl)],
                    1 - (0.65 if k % 2 else 0.3) * (1 - part))
        return out
    return draw


def _turn_tiles(a, b, cols: int, rows: int, axis: str, way: int, progress) -> np.ndarray:
    """Tiles with a on one side and b on the other, turning over; progress(column, row) → 0..1."""
    h, w = a.shape[:2]
    out = np.zeros_like(a)
    for c, r, x0, y0, x1, y1 in tiles(a.shape, cols, rows):
        p = smooth(clamp(progress(c, r)))
        img, angle = (a, 180 * p) if p < 0.5 else (b, 180 * p - 180)
        middle = ((x0 + x1 - w) / 2, (y0 + y1 - h) / 2, 0)
        put(out, img[y0:y1, x0:x1], turn(rect(x1 - x0, y1 - y0), axis, way * angle) + middle, 1 - 0.7 * hump(p))
    return out


@effect("Flipping tiles", "slots", 1.8)
def flip_tiles(rng):
    axis, way, cols, rows = rng.choice("xy"), rng.choice((1, -1)), 4, 7
    x, y = rng.choice((0, cols - 1)), rng.choice((0, rows - 1))  # the corner it begins from
    far = cols + rows - 2
    return lambda a, b, t: _turn_tiles(a, b, cols, rows, axis, way, lambda c, r: t * 2 - (abs(c - x) + abs(r - y)) / far)


@effect("Blinds", "slots", 1.3)
def blinds(rng):
    upright, way = rng.random() < 0.4, rng.choice((1, -1))
    cols, rows, axis = (7, 1, "y") if upright else (1, 11, "x")
    return lambda a, b, t: _turn_tiles(a, b, cols, rows, axis, way, lambda c, r: t * 1.4 - 0.4 * (c / 6 if upright else r / 10))
