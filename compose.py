"""Making a meme: text blocks of a base image are covered with text blocks cut out of other images
(the "text donors"), one donor block per replaced base block.

    meme = compose.make_meme(base_img, base_entry, [0, 2], [(img1, entry1, 0), (img2, entry2, 1)])

Entries are annotations (annotations.py); images are BGR arrays (imgutil.read_image).
"""
import cv2
import numpy as np

PAD = 0.15       # margin cut around a donor block, in its line height
GROW = 0.10      # a pasted block may stick out of the base block by this share of its size on each side
FLAT_STD = 14.0  # around a base block flatter than this (a caption bar) the text is filled with that color


def make_meme(base_img: np.ndarray, base_entry: dict, block_ids: list[int], donors: list[tuple]) -> np.ndarray:
    """block_ids: the base blocks to replace; donors: (image, entry, block id) for each, in the same order."""
    if len(block_ids) != len(donors):
        raise ValueError(f"{len(block_ids)} blocks to replace but {len(donors)} donors")
    out = base_img.copy()
    for i in block_ids:
        erase(out, base_entry, i)
    for i, (img, entry, j) in zip(block_ids, donors):
        paste(out, cut(img, entry, j), base_entry["blocks"][i]["box"])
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
    roi = img[ry0:ry1, rx0:rx1]
    roi[:] = cv2.inpaint(roi, mask, max(3, int(lh * 0.25)), cv2.INPAINT_TELEA)


def cut(img: np.ndarray, entry: dict, block_id: int) -> np.ndarray:
    """The donor block's pixels, with a small margin around the text."""
    block = entry["blocks"][block_id]
    h, w = img.shape[:2]
    x0, y0, x1, y1 = _clamp(_grow(block["box"], int(PAD * _line_height(entry, block))), w, h)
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
