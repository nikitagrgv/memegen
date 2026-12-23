"""The picture is cut, broken or put together of pieces."""
import math

import cv2
import numpy as np

from shorts.effects.base import clamp, darken, group, matrix, over, paste, smooth, tiles

effect = group("Pieces")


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
                m = matrix(a, 1, -side * 22 * p, side * p * w * 1.15, p * h * 0.12)
                cv2.copyTo(cv2.warpAffine(img, m, (w, h)), cv2.warpAffine(mask, m, (w, h), flags=cv2.INTER_NEAREST), out)
        return out if t < 1 else b
    return draw


def _piece(out, img, polygon: np.ndarray, angle: float, scale: float, dx: float, dy: float) -> None:
    """A piece of img, turned and scaled around its middle and moved, onto out in place."""
    h, w = img.shape[:2]
    x0, y0 = np.maximum(np.floor(polygon.min(0)).astype(int), 0)
    x1, y1 = np.minimum(np.ceil(polygon.max(0)).astype(int) + 1, (w, h))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    mask = cv2.fillPoly(np.zeros((y1 - y0, x1 - x0), np.uint8), [np.int32(np.round(polygon - (x0, y0)))], 255)
    size = math.ceil(math.hypot(x1 - x0, y1 - y0) * scale) + 2
    m = cv2.getRotationMatrix2D(((x1 - x0) / 2, (y1 - y0) / 2), angle, scale)
    m[:, 2] += (size - (x1 - x0)) / 2, (size - (y1 - y0)) / 2
    x, y = round((x0 + x1 - size) / 2 + dx), round((y0 + y1 - size) / 2 + dy)
    ox0, oy0, ox1, oy1 = max(0, x), max(0, y), min(w, x + size), min(h, y + size)
    if ox0 >= ox1 or oy0 >= oy1:
        return
    turned, where = cv2.warpAffine(img[y0:y1, x0:x1], m, (size, size)), cv2.warpAffine(mask, m, (size, size), flags=cv2.INTER_NEAREST)
    part = np.s_[oy0 - y:oy1 - y, ox0 - x:ox1 - x]
    cv2.copyTo(turned[part], where[part], out[oy0:oy1, ox0:ox1])


@effect("Broken glass", "glass", 1.8)
def shatter(rng):
    cols, rows = 5, 8
    inner = lambda i, n: rng.uniform(-0.38, 0.38) if 0 < i < n else 0
    points = np.array([[((c + inner(c, cols)) / cols, (r + inner(r, rows)) / rows) for c in range(cols + 1)] for r in range(rows + 1)])
    glass = []  # (three corners, how it flies: aside, up, turning, when)
    for r in range(rows):
        for c in range(cols):
            p, q, s, u = points[r, c], points[r, c + 1], points[r + 1, c + 1], points[r + 1, c]
            for corners in ((p, q, s), (p, s, u)) if rng.random() < 0.5 else ((p, q, u), (q, s, u)):
                middle = np.mean(corners, 0) - 0.5
                glass.append((np.array(corners), middle[0] * rng.uniform(0.6, 2.2), rng.uniform(0, 0.5), rng.uniform(-400, 400),
                              0.1 * float(np.hypot(*middle))))

    def draw(a, b, t):
        h, w = a.shape[:2]
        if t < 0.12:  # cracks first
            out = a.copy()
            for corners, *_ in glass[:max(1, round(len(glass) * t / 0.08))]:
                cv2.polylines(out, [np.int32(corners * (w, h))], True, (255, 255, 255), max(1, w // 400), cv2.LINE_AA)
            return out
        out = b.copy()
        for corners, aside, up, turning, late in glass:
            p = max(0, (t - 0.12 - late) / 0.72)
            _piece(out, a, corners * (w, h), turning * p, max(0.05, 1 - 0.35 * p), aside * w * p, h * (1.9 * p * p - up * p))
        return out
    return draw


@effect("Katana", "slash", 1.5)
def katana(rng):
    way, slope = rng.choice((1, -1)), rng.uniform(0.35, 0.75)

    def draw(a, b, t):
        h, w = a.shape[:2]
        y0, y1 = h / 2 + way * slope * w / 2, h / 2 - way * slope * w / 2  # where the cut is, at the left and at the right
        if t < 0.3:
            p = clamp(t / 0.14)
            out = darken(a, 1 - 0.35 * p).copy()
            cv2.line(out, (0, round(y0)), (round(w * p), round(y0 + (y1 - y0) * p)), (255, 255, 255), max(1, round(w * 0.012 * (1 - t / 0.3))), cv2.LINE_AA)
            return out
        p = ((t - 0.3) / 0.7) ** 2.2
        out = b.copy()
        for side in (-1, 1):  # the upper part slides along the cut and away, and so does the lower one
            edge = -h if side < 0 else 2 * h
            mask = cv2.fillPoly(np.zeros((h, w), np.uint8), [np.int32([(0, y0), (w, y1), (w, edge), (0, edge)])], 255)
            m = np.float32([[1, 0, -side * way * p * w * 0.7], [0, 1, side * p * h * 0.95]])
            cv2.copyTo(cv2.warpAffine(darken(a, 0.65 + 0.35 * clamp((t - 0.3) / 0.1)), m, (w, h)), cv2.warpAffine(mask, m, (w, h), flags=cv2.INTER_NEAREST), out)
        return out
    return draw


@effect("Melt", "wobble", 2.0)
def melt(rng):
    """As in Doom."""
    late = [rng.random()]
    for _ in range(53):
        late.append(clamp(late[-1] + rng.uniform(-0.22, 0.22)))

    def draw(a, b, t):
        h, out = a.shape[0], b.copy()
        for c, _, x0, _, x1, _ in tiles(a.shape, len(late), 1):
            y = round(h * max(0, 1.45 * t - 0.4 * late[c]) ** 1.6)
            if y < h:
                out[y:, x0:x1] = a[:h - y, x0:x1]
        return out
    return draw


@effect("Slot machine", "slots", 2.2)
def slots(rng):
    way, reels = rng.choice((1, -1)), 5

    def draw(a, b, t):
        h, out = a.shape[0], np.empty_like(a)
        for c, _, x0, _, x1, _ in tiles(a.shape, reels, 1):
            p = clamp(t / (0.55 + 0.09 * c))  # they stop one after another
            turns = 5 + 2 * c  # an odd number: b is at the end
            p = p ** 1.3  # not at full speed at once
            at, speed = turns * (1 - (1 - p) ** 2.2), turns * 2.2 * (1 - p) ** 1.2
            y, pair = round(at % 1 * h), (a, b) if int(at) % 2 == 0 else (b, a)
            strip = np.concatenate([img[:, x0:x1] for img in pair][::way])
            y = y if way > 0 else h - y
            strip = strip[y:y + h]
            k = min(h // 5, round(speed * h * 0.025))
            out[:, x0:x1] = cv2.blur(strip, (1, k)) if k > 2 and 0 < p < 1 and t > 0.03 else strip
        return out
    return draw


@effect("Falling blocks", "slots", 2.0)
def blocks(rng):
    cols, rows = 5, 9
    late = {(c, r): (rows - 1 - r) / rows * 0.6 + rng.uniform(0, 0.12) for r in range(rows) for c in range(cols)}  # the bottom ones first

    def draw(a, b, t):
        out = a.copy()
        for c, r, x0, y0, x1, y1 in tiles(a.shape, cols, rows):
            p = clamp((t - late[c, r]) / 0.24)
            if p:
                paste(out, b[y0:y1, x0:x1], x0, round(y0 - (1 - p * p) * y1))
        return out
    return draw


@effect("Popping tiles", "pops", 1.6)
def pop_tiles(rng):
    cols, rows = 6, 10
    late = {(c, r): rng.uniform(0, 0.68) for r in range(rows) for c in range(cols)}

    def draw(a, b, t):
        out = a.copy()
        for c, r, x0, y0, x1, y1 in tiles(a.shape, cols, rows):
            p = clamp((t - late[c, r]) / 0.3)
            size = p * (1 + 0.9 * (1 - p) * p * 2)  # a bit too big on the way
            tw, th = round((x1 - x0) * size), round((y1 - y0) * size)
            if tw > 1 and th > 1:
                piece = b[y0:y1, x0:x1] if size == 1 else cv2.resize(b[y0:y1, x0:x1], (tw, th), interpolation=cv2.INTER_LINEAR)
                paste(out, piece, (x0 + x1 - tw) // 2, (y0 + y1 - th) // 2)
        return out
    return draw


@effect("Checkerboard", "slots", 1.5)
def checkers(rng):
    cols, rows, odd = 6, 10, rng.choice((0, 1))

    def draw(a, b, t):
        out = a.copy()
        for c, r, x0, y0, x1, y1 in tiles(a.shape, cols, rows):
            p = clamp(2 * t - (c + r + odd) % 2)
            x = x0 + round((x1 - x0) * smooth(p))
            out[y0:y1, x0:x] = b[y0:y1, x0:x]
        return out
    return draw


@effect("Solitaire", "boing", 3.0)
def solitaire(rng):
    """Cards with b bounce over a and leave copies of themselves, as when one wins in the old Windows game."""
    cards = [(rng.uniform(0, 0.7), rng.uniform(0, 0.2), rng.choice((1, -1)) * rng.uniform(0.5, 1.1), 0.13 * k) for k in range(4)]

    def draw(a, b, t):
        h, w = a.shape[:2]
        cw, ch, out = w // 4, h // 4, a.copy()
        card = cv2.resize(b, (cw, ch), interpolation=cv2.INTER_AREA)
        cv2.rectangle(card, (0, 0), (cw - 1, ch - 1), (255, 255, 255), max(2, w // 200))
        for x, y, vx, start in cards:
            vy = 0.0
            for _ in range(round(max(0, t - start) * 90)):
                paste(out, card, round(x * w), round(y * h))
                x, vy = x + vx / 45, vy + 0.0045
                y += vy
                if y > 0.75:
                    y, vy = 0.75, -vy * 0.8
        grown = clamp((t - 0.72) / 0.28)
        return out if not grown else over(out, b, max(0.01, smooth(grown)))
    return draw
