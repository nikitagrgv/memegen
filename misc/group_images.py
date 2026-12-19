"""Draws the VK community's pictures: text in a dark rectangle on a gradient of color cells.

    python misc/group_images.py        → misc/images/: all of PICTURES

The cells are what a 256-color GIF makes of a smooth gradient. The colors are picked for a test picture (the
gradient with a wide rectangle over its middle), as in the GIF the community's fourth test post had. What that
rectangle hid has few colors of its own, which makes the big uneven cells in the middle.
"""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

DIR = Path(__file__).parent / "images"

# file: (width, height, lines of text, size of the text and the rectangle: 1 as in the preview)
PICTURES = {
    "preview.png": (800, 600, ("спам", "мемы"), 1),
    "cover.png": (1920, 768, ("спам", "мемы"), 2),  # the size VK asks for; phones cut off the sides
    "attention.png": (800, 600, ("ВНИМАНИЕ",), 1),
}

TEXT_SCALE, TEXT_THICKNESS = 2.2, 5
LINE_GAP = 26  # between the lines' letters
PADDING = 36   # from the letters to the rectangle's edge
DARK, WHITE = 25, 255


def to_pil(bgr: np.ndarray) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def background(w: int, h: int) -> np.ndarray:
    y, x = np.mgrid[0:h, 0:w]
    gradient = np.dstack([x / w * 255, y / h * 255, 255 - x / w * 200]).astype(np.uint8)  # BGR
    at = lambda px, py: (round(px * w / 800), round(py * h / 600))  # the test picture was 800×600
    (x0, y0), (x1, y1), k = at(60, 220), at(740, 400), h / 600
    test = gradient.copy()
    cv2.rectangle(test, (x0, y0), (x1, y1), (DARK,) * 3, -1)
    cv2.putText(test, "memebot test 4", at(120, 300), cv2.FONT_HERSHEY_SIMPLEX, 2.2 * k, (WHITE,) * 3, round(5 * k), cv2.LINE_AA)
    cv2.putText(test, "picture as a GIF document", at(130, 370), cv2.FONT_HERSHEY_SIMPLEX, 1.3 * k, (220,) * 3, round(3 * k), cv2.LINE_AA)
    gif = to_pil(test).quantize(colors=256, method=Image.Quantize.MEDIANCUT)
    out = np.array(gif.convert("RGB"))
    cells = to_pil(gradient).quantize(palette=gif, dither=Image.Dither.NONE)  # the gradient in the same colors
    hidden = slice(y0 - 1, y1 + 3), slice(x0 - 1, x1 + 3)
    out[hidden] = np.asarray(cells.convert("RGB"))[hidden]
    return out


def letters(text: str, size: float) -> np.ndarray:
    """How much of each pixel the text covers, 0..1, cropped to the letters. OpenCV 5's font has Cyrillic."""
    canvas = np.zeros((800, 2400), np.uint8)
    cv2.putText(canvas, text, (100, 400), cv2.FONT_HERSHEY_SIMPLEX, TEXT_SCALE * size, 255, round(TEXT_THICKNESS * size), cv2.LINE_AA)
    ys, xs = np.nonzero(canvas > 40)
    return canvas[ys.min():ys.max() + 1, xs.min():xs.max() + 1] / 255


def draw(width: int, height: int, text: tuple[str, ...], size: float) -> Image.Image:
    lines, gap, pad = [letters(t, size) for t in text], round(LINE_GAP * size), round(PADDING * size)
    w, h = max(line.shape[1] for line in lines), sum(line.shape[0] for line in lines) + gap * (len(lines) - 1)
    left, top = (width - w) // 2, (height - h) // 2
    img = background(width, height)
    img[top - pad:top + h + pad, left - pad:left + w + pad] = DARK
    for line in lines:
        lh, lw = line.shape
        x0 = left + (w - lw) // 2
        area = img[top:top + lh, x0:x0 + lw]
        area[:] = (area + (WHITE - area.astype(float)) * line[..., None]).round()
        top += lh + gap
    return Image.fromarray(img)


if __name__ == "__main__":
    DIR.mkdir(exist_ok=True)
    for name, picture in PICTURES.items():
        draw(*picture).save(DIR / name)
        print(f"Saved {DIR / name}")
