"""Images: download, decode, read and write with OpenCV. cv2.imread/imwrite can't open paths with
non-ASCII characters on Windows (dataset names may be Cyrillic), so the bytes go through numpy."""
import os
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np


def download(url: str, attempts: int = 3) -> bytes:
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(1 + attempt)


def extension(data: bytes) -> str:
    """File extension for image bytes; ValueError if they aren't an image."""
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:4] == b"GIF8":
        return ".gif"
    raise ValueError("not an image")


def decode(data: bytes) -> np.ndarray:
    """BGR image; ValueError if the bytes aren't an image OpenCV can read."""
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("can't decode the image")
    return img


def read_image(path: Path) -> np.ndarray:
    try:
        return decode(Path(path).read_bytes())
    except ValueError:
        raise ValueError(f"Can't read the image {Path(path).name}") from None


def write_bytes(path: Path, data: bytes) -> None:
    """Write via a temp file, so a crash never leaves a half-written file behind."""
    tmp = Path(path).with_name(Path(path).name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_jpeg(path: Path, img: np.ndarray, quality: int = 92) -> None:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("Can't encode the image")
    write_bytes(path, buf.tobytes())
