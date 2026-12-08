"""Reading and writing images with OpenCV. cv2.imread/imwrite can't open paths with non-ASCII
characters on Windows (dataset names may be Cyrillic), so the bytes go through numpy instead."""
import os
from pathlib import Path

import cv2
import numpy as np


def read_image(path: Path) -> np.ndarray:
    """BGR image; ValueError if the file isn't an image OpenCV can read."""
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Can't read the image {Path(path).name}")
    return img


def write_jpeg(path: Path, img: np.ndarray, quality: int = 92) -> None:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("Can't encode the image")
    tmp = Path(path).with_name(Path(path).name + ".tmp")
    tmp.write_bytes(buf.tobytes())
    os.replace(tmp, path)
