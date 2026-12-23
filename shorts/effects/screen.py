"""Something is wrong with the screen, or with the tape."""
import math

import cv2
import numpy as np

from shorts.effects.base import clamp, group, hump, mix, remap, smooth, whiten

effect = group("Screen")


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
        out[y:y + nh, x:x + nw] = whiten(cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA), 0.85 * (1 - sy) ** 3)
        return out
    return draw


def _noise(shape, seeds, size: int = 3) -> np.ndarray:
    """Gray grains of this size, in pixels, as a BGR picture."""
    h, w = shape[:2]
    small = seeds.integers(0, 256, (h // size + 1, w // size + 1), np.uint8)
    return cv2.cvtColor(cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)


@effect("TV noise", "static", 1.2)
def snow(rng):
    seeds = np.random.default_rng(rng.getrandbits(32))

    def draw(a, b, t):
        h = a.shape[0]
        out = mix(a if t < 0.5 else b, _noise(a.shape, seeds), smooth(clamp(1.25 * hump(t))))
        if out is not a and out is not b:
            y = round((t * 3 % 1) * h)  # a brighter band runs down
            out[y:y + h // 9] = whiten(out[y:y + h // 9], 0.3 * hump(t))
        return out
    return draw


@effect("Rewind", "rewind", 1.8)
def rewind(rng):
    seeds = np.random.default_rng(rng.getrandbits(32))

    def draw(a, b, t):
        h, w = a.shape[:2]
        amount = clamp(1.6 * hump(t))
        img = a if t < 0.5 else b
        gray = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        out = np.roll(mix(img, gray, 0.55 * amount), round(rng.uniform(-0.012, 0.012) * amount * h), 0)
        noise = _noise((h // 8, w), seeds, 4)
        for k in range(3):  # bands of noise run up, with the picture torn sideways at them
            y, n = round(((k / 3 - t * 2.3) % 1) * h), round(h * 0.05 * amount)
            if n > 1:
                band = np.roll(out[y:y + n], round(rng.uniform(0.05, 0.16) * w * amount), 1)
                out[y:y + n] = cv2.addWeighted(band, 0.45, noise[:len(band)], 0.55, 0)
        if amount > 0.5:
            size, x, y = w / 540, round(w * 0.07), round(h * 0.82)
            for k in range(2):
                left = x + k * round(26 * size)
                cv2.fillPoly(out, [np.int32([(left, y), (left + 24 * size, y - 16 * size), (left + 24 * size, y + 16 * size)])], (255, 255, 255))
            cv2.putText(out, "REW", (x + round(66 * size), y + round(14 * size)), cv2.FONT_HERSHEY_DUPLEX, 1.3 * size, (255, 255, 255), max(1, round(3 * size)), cv2.LINE_AA)
        return out
    return draw


@effect("Lost signal", "glitch", 1.7)
def signal(rng):
    way = rng.choice((1, -1))

    def draw(a, b, t):
        h, w = a.shape[:2]
        bar = h // 12  # the black bar between two pictures of an old TV
        at = 3 * smooth(t)  # a, b, a, b
        first, second = (a, b) if int(at) % 2 == 0 else (b, a)
        black = np.zeros((bar, w, 3), np.uint8)
        y = round(at % 1 * (h + bar))
        long = np.concatenate((first, black, second)) if way > 0 else np.concatenate((second, black, first))
        out = long[y:y + h] if way > 0 else long[h + bar - y:2 * h + bar - y]
        return remap(out, lambda x, y: (x + hump(t) * w * 0.16 * np.sin(y / h * 5 + t * 25) * np.abs(y / h * 2) ** 2, y))
    return draw
