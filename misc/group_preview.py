"""Draws the VK community's preview picture: "спам мемы" in a dark rectangle on a gradient of color cells.

    python misc/group_preview.py [file.png]        → output/group_preview.png by default

The cells are what a 256-color GIF makes of a smooth gradient. The colors are picked for a test picture (GRADIENT
with a wide rectangle over its middle), as in the GIF the community's fourth test post had. What that rectangle
hid has few colors of its own, which makes the big uneven cells in the middle.
"""
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

W, H = 800, 600
LINES = ("спам", "мемы")
TEXT_SCALE, TEXT_THICKNESS = 2.2, 5
LINE_GAP = 26   # between the lines' letters
PADDING = 36    # from the letters to the rectangle's edge
DARK, WHITE = 25, 255
HIDDEN = (slice(219, 403), slice(59, 743))  # rows and columns the test picture's rectangle covers, with its edge

y, x = np.mgrid[0:H, 0:W]
GRADIENT = np.dstack([x / W * 255, y / H * 255, 255 - x / W * 200]).astype(np.uint8)  # BGR


def to_pil(bgr: np.ndarray) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def background() -> np.ndarray:
    test = GRADIENT.copy()
    cv2.rectangle(test, (60, 220), (740, 400), (DARK,) * 3, -1)
    cv2.putText(test, "memebot test 4", (120, 300), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (WHITE,) * 3, 5, cv2.LINE_AA)
    cv2.putText(test, "picture as a GIF document", (130, 370), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (220,) * 3, 3, cv2.LINE_AA)
    gif = to_pil(test).quantize(colors=256, method=Image.Quantize.MEDIANCUT)
    out = np.array(gif.convert("RGB"))
    cells = to_pil(GRADIENT).quantize(palette=gif, dither=Image.Dither.NONE)  # the gradient in the same colors
    out[HIDDEN] = np.asarray(cells.convert("RGB"))[HIDDEN]
    return out


def letters(text: str) -> np.ndarray:
    """How much of each pixel the text covers, 0..1, cropped to the letters. OpenCV 5's font has Cyrillic."""
    canvas = np.zeros((600, 1600), np.uint8)
    cv2.putText(canvas, text, (100, 350), cv2.FONT_HERSHEY_SIMPLEX, TEXT_SCALE, 255, TEXT_THICKNESS, cv2.LINE_AA)
    ys, xs = np.nonzero(canvas > 40)
    return canvas[ys.min():ys.max() + 1, xs.min():xs.max() + 1] / 255


def draw() -> Image.Image:
    lines = [letters(text) for text in LINES]
    w, h = max(line.shape[1] for line in lines), sum(line.shape[0] for line in lines) + LINE_GAP * (len(lines) - 1)
    left, top = (W - w) // 2, (H - h) // 2
    img = background()
    img[top - PADDING:top + h + PADDING, left - PADDING:left + w + PADDING] = DARK
    for line in lines:
        lh, lw = line.shape
        x0 = left + (w - lw) // 2
        area = img[top:top + lh, x0:x0 + lw]
        area[:] = (area + (WHITE - area.astype(float)) * line[..., None]).round()
        top += lh + LINE_GAP
    return Image.fromarray(img)


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "output" / "group_preview.png"
    path.parent.mkdir(exist_ok=True)
    draw().save(path)
    print(f"Saved {path}")
