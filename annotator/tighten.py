"""Fitting a text line's box to its letters.

The detector's boxes are loose, by about 1/6 of the line's height on each side, and sometimes cut off a
tail of a letter. tighten() looks at the pixels and finds the box of the letters themselves (the "ink",
with their outline), with no margin. How much margin to leave when the text is cut out for a meme is
decided there (compose.py).

On a plain background the ink is whatever differs from it. On a photo it's the strokes of the text's color
that are brighter or darker than what's around them, looked for only within the box; a side where they blend
into the photo stays where the detector put it: a loose box is better than cut letters.
Tuned on real memes, see tests/test_tighten.py.
"""
import cv2
import numpy as np

# Lengths are in line heights, colors are 0..255 per channel.
REACH = 0.2         # on a plain background ink is looked for this far outside the box too
BAND = 0.08         # the box's outermost band, this thick, is taken for background
CORE = 0.25         # inside the box by this much there's only text (and the background)
MAX_MOVE = 0.4      # a side that would move further than this stays: something went wrong
MAX_MOVE_PHOTO = 0.28  # the same on a photo: further is rather a letter not found than a margin
PLAIN_DIST = 24     # pixels this close to the background's color are background: JPEG noise
PLAIN_SHARE = 0.75  # a background is plain when at least this share of the band is such pixels
MIN_CONTRAST = 40   # fainter text can't be told from noise: the box stays
TEXT_DIST = 90      # on a photo: pixels further than this from the text's color aren't text
OUTLINE = 0.15      # the thickest outline of letters on a photo
OUTLINE_DIST, OUTLINE_SHARE = 60, 0.7  # it is one: at least this share of the pixels are this close to one color


def tighten(img: np.ndarray, box: list) -> list:
    """BGR image, a line's box [x0, y0, x1, y1] from the detector → the box of its letters; the same box
    when they can't be told from the background."""
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    lh = min(x1 - x0, y1 - y0)
    g = max(2, round(REACH * lh))
    cx0, cy0, cx1, cy1 = max(0, x0 - g), max(0, y0 - g), min(w, x1 + g), min(h, y1 + g)
    crop = img[cy0:cy1, cx0:cx1]
    inner = [x0 - cx0, y0 - cy0, x1 - cx0, y1 - cy0]  # the box in the crop
    goes_on = [cx0 > 0, cy0 > 0, cx1 < w, cy1 < h]    # the sides where the image goes on beyond the crop
    plain, ink = _ink_on_plain(crop, inner)
    if not plain:
        ink = _ink_on_photo(crop, inner)
    if ink is None:
        return list(box)
    ink = _text_pieces(ink, inner, goes_on, plain)
    ys, xs = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not len(xs):
        return list(box)
    found = [cx0 + int(xs[0]), cy0 + int(ys[0]), cx0 + int(xs[-1]) + 1, cy0 + int(ys[-1]) + 1]
    if not plain:  # on a plain background the outline is ink itself
        o = _outline(crop, ink, lh)
        found = [max(x0, found[0] - o), max(y0, found[1] - o), min(x1, found[2] + o), min(y1, found[3] + o)]
    most = (MAX_MOVE if plain else MAX_MOVE_PHOTO) * lh
    return [f if abs(f - b) <= most else b for f, b in zip(found, box)]


def _ink_on_plain(crop: np.ndarray, inner: list) -> tuple[bool, np.ndarray | None]:
    """(is the background around the text plain, where the pixels differ from it: None if hardly any do)."""
    x0, y0, x1, y1 = inner
    part = crop[y0:y1, x0:x1]
    t = max(1, round(BAND * min(x1 - x0, y1 - y0)))
    band = np.concatenate([p.reshape(-1, 3) for p in (part[:t], part[-t:], part[:, :t], part[:, -t:])])
    back = np.median(band, axis=0)
    if (np.abs(band - back).max(axis=1) <= PLAIN_DIST).mean() < PLAIN_SHARE:
        return False, None
    dist = np.abs(crop - back).max(axis=2)
    contrast = np.percentile(dist[y0:y1, x0:x1], 98)
    return True, dist > max(PLAIN_DIST, 0.25 * contrast) if contrast >= MIN_CONTRAST else None


def _ink_on_photo(crop: np.ndarray, inner: list) -> np.ndarray | None:
    """Strokes of one color, brighter or darker than what's around them, whichever there's more of."""
    lh = min(inner[2] - inner[0], inner[3] - inner[1])
    k = max(3, round(0.4 * lh)) | 1  # wider than a letter's stroke
    kernel, core, best = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)), _core(inner), None
    for op in (cv2.MORPH_TOPHAT, cv2.MORPH_BLACKHAT):
        hat = cv2.morphologyEx(crop, op, kernel).max(axis=2)
        level = np.percentile(hat[core], 90)  # how much the strokes stand out
        if best is None or level > best[0]:
            best = level, hat
    level, hat = best
    if level < MIN_CONTRAST:
        return None
    color = np.median(crop[core][hat[core] >= level], axis=0)
    return (hat > 0.6 * level) & (np.abs(crop - color).max(axis=2) <= TEXT_DIST)


def _core(inner: list) -> tuple[slice, slice]:
    x0, y0, x1, y1 = inner
    m = int(CORE * min(x1 - x0, y1 - y0))
    return slice(y0 + m, y1 - m), slice(x0 + m, x1 - m)


def _text_pieces(ink: np.ndarray, inner: list, goes_on: list, plain: bool) -> np.ndarray:
    """The ink without the pieces that aren't this line's text. Pieces that get into the middle of the line are
    text; so are those that don't go on beyond the crop: dots, accents, commas. The rest are frames and the
    neighbor lines. Letters touching a frame go on beyond the crop too: only what's within the box counts. On
    a photo that goes for every piece, as any may be joined to something on the photo, and small ones are noise."""
    x0, y0, x1, y1 = inner
    lh = min(x1 - x0, y1 - y0)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    x, y, w, h, area = stats.T
    ih, iw = ink.shape
    out = (goes_on[0] & (x <= 0)) | (goes_on[1] & (y <= 0)) | (goes_on[2] & (x + w >= iw)) | (goes_on[3] & (y + h >= ih))
    middle = np.zeros(n, bool)
    middle[np.unique(labels[_core(inner)])] = True
    real = area >= max(3, 0.002 * lh * lh)  # not a speck
    real[0] = False                          # the background
    if plain:
        text, within = (real & ~out)[labels], real & middle
    else:
        text, within = np.zeros(ink.shape, bool), real & (middle | ~out & (area >= 0.01 * lh * lh))
    text[y0:y1, x0:x1] |= within[labels[y0:y1, x0:x1]]
    return text


def _outline(crop: np.ndarray, ink: np.ndarray, lh: int) -> int:
    """How thick the letters' outline is, in pixels: the rings around them that are of one color. 0 if that
    color doesn't end near the letters: then it's the photo's."""
    away = cv2.distanceTransform((~ink).astype(np.uint8), cv2.DIST_L2, 3)
    ring = crop[(away > 1) & (away <= 2)]  # the first pixel is a mix with the letter's color
    if not len(ring):
        return 0
    color, most = np.median(ring, axis=0), max(3, round(OUTLINE * lh))
    for r in range(2, most + 1):
        ring = crop[(away > r - 1) & (away <= r)]
        if not len(ring) or (np.abs(ring - color).max(axis=1) <= OUTLINE_DIST).mean() < OUTLINE_SHARE:
            return r - 1 if r > 2 else 0
    return 0
