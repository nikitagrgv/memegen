"""What the transitions are made with: the list of them, and drawing helpers."""
from __future__ import annotations

import functools
import math
import random
from collections.abc import Callable
from typing import NamedTuple

import cv2
import numpy as np

Draw = Callable[[np.ndarray, np.ndarray, float], np.ndarray]


class Effect(NamedTuple):
    label: str
    group: str
    make: Callable[[random.Random], Draw]
    sound: str      # what it sounds like, see sfx.py
    stretch: float  # how long it takes, as a share of the length set for the transitions


EFFECTS: dict[str, Effect] = {}


def group(name: str):
    """The decorator for the effects of a group: effect = group("3D"), then @effect("Cube", "whoosh", 1.2). It sees to it
    that draw() gives a at 0 and b at 1: an effect has to get close to them by itself, but not to match every pixel."""
    def effect(label: str, sound: str = "whoosh", stretch: float = 1.0):
        def add(function):
            @functools.wraps(function)
            def make(rng):
                draw = function(rng)
                return lambda a, b, t: a if t <= 0 else b if t >= 1 else draw(a, b, t)
            EFFECTS[function.__name__] = Effect(label, name, make, sound, stretch)
            return make
        return add
    return effect


# ---------------------------------------------------------------- how things move: all take t from 0 to 1

def clamp(t: float) -> float:
    return min(max(t, 0.0), 1.0)


def smooth(t: float) -> float:
    """0 → 1, slow at both ends."""
    return t * t * t * (t * (6 * t - 15) + 10)


def hump(t: float) -> float:
    """0 → 1 → 0, the top in the middle."""
    return math.sin(math.pi * clamp(t))


def bounce(t: float) -> float:
    """0 → 1, as something dropped on the floor."""
    for end, start, floor in ((1, 0, 0), (2, 1.5, 0.75), (2.5, 2.25, 0.9375), (2.75, 2.625, 0.984375)):
        if t < end / 2.75:
            return 7.5625 * (t - start / 2.75) ** 2 + floor
    return 1.0


# ---------------------------------------------------------------- moving a picture

def matrix(img, scale=1.0, angle=0.0, dx=0.0, dy=0.0) -> np.ndarray:
    """Scaled and turned (degrees) around the picture's center, then moved."""
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, scale)
    m[:, 2] += dx, dy
    return m


def warp(img, *args, border=cv2.BORDER_REFLECT_101, **kw) -> np.ndarray:
    return cv2.warpAffine(img, matrix(img, *args, **kw), img.shape[1::-1], borderMode=border)


def over(under, img, *args, **kw) -> np.ndarray:
    """img, transformed, on top of a copy of under."""
    return cv2.warpAffine(img, matrix(img, *args, **kw), img.shape[1::-1], dst=under.copy(), borderMode=cv2.BORDER_TRANSPARENT)


def smear(img, moves: list[tuple[float, float]]) -> np.ndarray:
    """Motion blur: the average of the picture at each of these (scale, angle). At half the size, as it's a blur anyway."""
    h, w = img.shape[:2]
    small = cv2.resize(img, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
    total = np.zeros(small.shape, np.float32)
    for scale, angle in moves:
        cv2.accumulate(warp(small, scale, angle), total)
    return cv2.resize(cv2.convertScaleAbs(total, alpha=1 / len(moves)), (w, h), interpolation=cv2.INTER_LINEAR)


@functools.lru_cache(2)
def _pixels(w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    return np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))


def remap(img, move, border=cv2.BORDER_REFLECT_101, value=0) -> np.ndarray:
    """Bend the picture: move(x, y) → where each point is taken from, in pixels from the picture's center. What it gives has
    to change smoothly: it's asked for every 8th pixel only."""
    h, w = img.shape[:2]
    cols, rows = max(1, w // 8), max(1, h // 8)
    x, y = np.meshgrid((np.arange(cols, dtype=np.float32) + 0.5) * w / cols - w / 2, (np.arange(rows, dtype=np.float32) + 0.5) * h / rows - h / 2)
    mx, my = (full + cv2.resize((to - at).astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
              for full, to, at in zip(_pixels(w, h), move(x, y), (x, y)))
    return cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=border, borderValue=value)


def mix(a, b, t: float) -> np.ndarray:
    return a if t <= 0 else b if t >= 1 else cv2.addWeighted(a, 1 - t, b, t, 0)


def whiten(img, amount: float) -> np.ndarray:
    return cv2.convertScaleAbs(img, alpha=1 - amount, beta=255 * amount) if amount > 0 else img


def darken(img, light: float) -> np.ndarray:
    """light: 1 leaves it as it is, 0 is black."""
    return cv2.convertScaleAbs(img, alpha=light) if light < 0.995 else img


def tiles(shape, cols: int, rows: int) -> list[tuple[int, int, int, int, int, int]]:
    """The frame in cols × rows tiles: (column, row, x0, y0, x1, y1) of each."""
    h, w = shape[:2]
    xs, ys = [round(w * i / cols) for i in range(cols + 1)], [round(h * i / rows) for i in range(rows + 1)]
    return [(c, r, xs[c], ys[r], xs[c + 1], ys[r + 1]) for r in range(rows) for c in range(cols)]


def paste(out, piece, x: int, y: int) -> None:
    """The piece onto out in place, with its top left corner there; what sticks out of the frame is cut off."""
    h, w = out.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(w, x + piece.shape[1]), min(h, y + piece.shape[0])
    if x0 < x1 and y0 < y1:
        out[y0:y1, x0:x1] = piece[y0 - y:y1 - y, x0 - x:x1 - x]


# ---------------------------------------------------------------- in space

EYE = 2.0  # how far the viewer is from the screen, in screen widths


def rect(w: float, h: float, z: float = 0.0) -> np.ndarray:
    """The corners of an upright w × h plane with its middle at (0, 0, z): top left, top right, bottom right, bottom left."""
    return np.array([(-w / 2, -h / 2, z), (w / 2, -h / 2, z), (w / 2, h / 2, z), (-w / 2, h / 2, z)], np.float64)


def turn(points: np.ndarray, axis: str, degrees: float, at=(0.0, 0.0, 0.0)) -> np.ndarray:
    """Points turned around a line through at, along the axis: "y" (up), "x" (across)."""
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    m = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]] if axis == "y" else [[1, 0, 0], [0, c, -s], [0, s, c]])
    return (np.asarray(points) - at) @ m.T + at


def put(out, img, corners, light: float = 1.0, both_sides: bool = False) -> None:
    """Draw img onto out in place as a plane in space. corners as rect() gives them: (x, y, z) in pixels from the middle of the
    screen, z away from the viewer; at z = 0 things have their own size. From behind it isn't drawn, unless both_sides."""
    h, w = out.shape[:2]
    p = np.asarray(corners, np.float64)
    q = p[:, :2] * (EYE * w / np.maximum(EYE * w + p[:, 2], 0.05 * w))[:, None] + (w / 2, h / 2)
    x, y = q[:, 0], q[:, 1]
    area = np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y) / 2
    x0, y0 = max(0, math.floor(x.min())), max(0, math.floor(y.min()))
    x1, y1 = min(w, math.ceil(x.max())), min(h, math.ceil(y.max()))
    if (area < 0 and not both_sides) or abs(area) < 4 or x0 >= x1 or y0 >= y1:
        return
    ih, iw = img.shape[:2]
    m = cv2.getPerspectiveTransform(np.float32([[0, 0], [iw, 0], [iw, ih], [0, ih]]) - 0.5, np.float32(q - (x0, y0)) - 0.5)
    part = out[y0:y1, x0:x1]
    cv2.warpPerspective(darken(img, light), m, (x1 - x0, y1 - y0), dst=part, borderMode=cv2.BORDER_TRANSPARENT)
