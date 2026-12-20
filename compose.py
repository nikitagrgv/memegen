"""Making a meme: text blocks of a base image are covered with text blocks cut out of other images
(the "text donors"), one donor block per replaced base block.

    meme = compose.make_meme(base_img, base_entry, [0, 2], [(img1, entry1, 0), (img2, entry2, 1)])

Entries are annotations (annotations.py); images are BGR arrays (imgutil.read_image). Their boxes are right
around the letters: how much of the picture around a donor block is cut out with it is set by MARGIN.
"""
import math

import cv2
import numpy as np

# The margin around a donor block, the same on all its sides: the sum of these, in pixels of the image it's cut from.
# name: (default, min, max, label, help), as bake.OPTIONS
MARGIN = {
    "margin_px": (2.0, 0.0, 1000.0, "Text margin, px",
                  "How much of the picture around a donor's text is cut out with it, on each side: this many pixels "
                  "of the donor's image, plus the two percentages"),
    "margin_image": (0.0, 0.0, 100.0, "+ % of image",
                     "Added to the text margin: % of the donor's whole image (of its shorter side)"),
    "margin_block": (0.0, 0.0, 100.0, "+ % of text block",
                     "Added to the text margin: % of the donor's text block (of its shorter side, usually the height)"),
}
GROW = 0.10      # a pasted block may stick out of the base block by this share of its size on each side
FLAT_STD = 14.0  # around a base block flatter than this (a caption bar) the text is filled with that color


def check_margin(values: dict | None) -> dict:
    """All the MARGIN options, defaults for those not given; ValueError for an unknown one or a bad value."""
    if not isinstance(values or {}, dict) or not set(values or {}) <= set(MARGIN):
        raise ValueError(f"The margin takes {', '.join(MARGIN)}")
    out = {k: s[0] for k, s in MARGIN.items()} | (values or {})
    for k, v in out.items():
        _, lo, hi, label, _ = MARGIN[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError(f"{label} must be a number from {lo:g} to {hi:g}")
    return out


def make_meme(base_img: np.ndarray, base_entry: dict, block_ids: list[int], donors: list[tuple],
              margin: dict | None = None) -> np.ndarray:
    """block_ids: the base blocks to replace; donors: (image, entry, block id) for each, in the same order;
    margin: the MARGIN options, defaults for those not given."""
    margin = check_margin(margin)
    if len(block_ids) != len(donors):
        raise ValueError(f"{len(block_ids)} blocks to replace but {len(donors)} donors")
    out = base_img.copy()
    for i in block_ids:
        erase(out, base_entry, i)
    for i, (img, entry, j) in zip(block_ids, donors):
        paste(out, cut(img, entry, j, margin), base_entry["blocks"][i]["box"])
    return out


def erase(img: np.ndarray, entry: dict, block_id: int) -> None:
    """Remove a block's text in place: fill it with the background's color where the background is flat,
    else inpaint its lines from the pixels around them."""
    block = entry["blocks"][block_id]
    h, w = img.shape[:2]
    m = max(2, int(0.15 * _line_height(entry, block)))
    x0, y0, x1, y1 = _clamp(_grow(block["box"], m), w, h)
    ox0, oy0, ox1, oy1 = _clamp(_grow([x0, y0, x1, y1], m), w, h)
    ring = np.ones((oy1 - oy0, ox1 - ox0), bool)  # the band of pixels just around the block
    ring[y0 - oy0:y1 - oy0, x0 - ox0:x1 - ox0] = False
    around = img[oy0:oy1, ox0:ox1][ring]
    if len(around) and around.std(axis=0).max() < FLAT_STD:
        img[y0:y1, x0:x1] = np.median(around, axis=0).astype(img.dtype)
        return
    lh = _line_height(entry, block)
    rx0, ry0, rx1, ry1 = _clamp(_grow([x0, y0, x1, y1], int(lh)), w, h)  # inpaint near the block only: faster
    mask = np.zeros((ry1 - ry0, rx1 - rx0), np.uint8)
    for i in block["lines"]:
        lx0, ly0, lx1, ly1 = _clamp(_grow(entry["lines"][i]["box"], m), w, h)
        mask[ly0 - ry0:ly1 - ry0, lx0 - rx0:lx1 - rx0] = 255
    _inpaint(img[ry0:ry1, rx0:rx1], mask)


INPAINT_PX = 30_000  # inpaint at a resolution where the hole has at most about this many pixels
INPAINT_RADIUS = 3


def _inpaint(roi: np.ndarray, mask: np.ndarray) -> None:
    """Fill the masked pixels of roi in place from the pixels around them. The fill is a blur, which looks
    the same at any resolution, while inpainting at full size can take minutes (it grows with the hole's
    area times the radius squared), so it's done on a shrunk copy and scaled back."""
    holes = int(np.count_nonzero(mask))
    if not holes:
        return
    s = min(1.0, (INPAINT_PX / holes) ** 0.5)
    if s == 1.0:
        roi[:] = cv2.inpaint(roi, mask, INPAINT_RADIUS, cv2.INPAINT_TELEA)
        return
    size = (max(1, round(roi.shape[1] * s)), max(1, round(roi.shape[0] * s)))
    small = cv2.inpaint(cv2.resize(roi, size, interpolation=cv2.INTER_AREA),
                        cv2.dilate(cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST), np.ones((3, 3), np.uint8)),
                        INPAINT_RADIUS, cv2.INPAINT_TELEA)
    filled = cv2.resize(small, (roi.shape[1], roi.shape[0]), interpolation=cv2.INTER_LINEAR)
    roi[mask > 0] = filled[mask > 0]


def cut(img: np.ndarray, entry: dict, block_id: int, margin: dict) -> np.ndarray:
    """The donor block's pixels, with the margin (check_margin()) around the text."""
    box = entry["blocks"][block_id]["box"]
    h, w = img.shape[:2]
    m = (margin["margin_px"] + margin["margin_image"] / 100 * min(w, h)
         + margin["margin_block"] / 100 * min(box[2] - box[0], box[3] - box[1]))
    x0, y0, x1, y1 = _clamp(_grow(box, math.floor(m + 0.5)), w, h)
    return img[y0:y1, x0:x1].copy()


def paste(out: np.ndarray, piece: np.ndarray, box: list) -> None:
    """Scale the piece (keeping its proportions) to fit the box, a bit grown, and paste it centered on it."""
    h, w = out.shape[:2]
    ph, pw = piece.shape[:2]
    x0, y0, x1, y1 = box
    s = min((x1 - x0) * (1 + 2 * GROW) / pw, (y1 - y0) * (1 + 2 * GROW) / ph, w / pw, h / ph)
    nw, nh = max(1, round(pw * s)), max(1, round(ph * s))
    px = min(max(0, round((x0 + x1 - nw) / 2)), w - nw)
    py = min(max(0, round((y0 + y1 - nh) / 2)), h - nh)
    out[py:py + nh, px:px + nw] = cv2.resize(piece, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)


def _line_height(entry: dict, block: dict) -> float:
    heights = [entry["lines"][i]["box"][3] - entry["lines"][i]["box"][1] for i in block["lines"]]
    return float(np.median(heights)) if heights else float(block["box"][3] - block["box"][1])


def _grow(box: list, m: int) -> list:
    return [box[0] - m, box[1] - m, box[2] + m, box[3] + m]


def _clamp(box: list, w: int, h: int) -> list:
    x0, y0, x1, y1 = (int(v) for v in box)
    return [max(0, x0), max(0, y0), min(w, max(x1, x0 + 1)), min(h, max(y1, y0 + 1))]
