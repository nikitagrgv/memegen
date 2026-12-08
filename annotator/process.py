"""Annotating a dataset: download the images of its single-image posts and find the text on them.
Results go to data/<dataset>/annotations.json (see annotations.py), saved every few seconds, so
a stopped run keeps what it did; the next run continues with the rest (and retries failures)."""
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import annotations
import datasets
import imgutil
from annotator.detect import INFO, Detector

DOWNLOAD_WORKERS = 6
SAVE_EVERY = 10  # seconds
EXTS = (".jpg", ".png", ".webp", ".gif")


def run(name: str, redo: bool = False, status=print, progress=lambda done, total: None) -> dict:
    """redo: detect again on posts that already have results (their images aren't downloaded again).
    An exception from progress() (e.g. the page went away) stops the run; what was done is saved."""
    ds = datasets.load(name)
    folder = datasets.folder(ds.name)
    entries = annotations.load(ds.name)

    def needs_work(p):
        e = entries.get(annotations.key(p))
        return redo or e is None or "error" in e

    todo = [p for p in ds.posts if annotations.single_image(p) and needs_work(p)]
    if not todo:
        return {"processed": 0, "failed": 0}
    status("Loading the text detector…")
    detector = Detector(status)
    (folder / "images").mkdir(exist_ok=True)
    status("Downloading images…")

    done = failed = 0
    saved_at = time.time()
    ex = ThreadPoolExecutor(DOWNLOAD_WORKERS)
    try:
        futures = {ex.submit(fetch_image, folder, p): p for p in todo}
        for f in as_completed(futures):
            k = annotations.key(futures[f])
            try:
                rel = f.result()
                img = imgutil.read_image(folder / rel)
                entries[k] = {"image": rel, "w": img.shape[1], "h": img.shape[0], **detector(img)}
            except Exception as e:  # a bad download or image: recorded on the post, the run goes on
                entries[k] = {"error": f"{type(e).__name__}: {e}"}
                failed += 1
            done += 1
            progress(done, len(todo))
            if time.time() - saved_at > SAVE_EVERY:
                annotations.save(ds.name, entries, INFO)
                saved_at = time.time()
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
        annotations.save(ds.name, entries, INFO)
    return {"processed": done, "failed": failed}


def fetch_image(folder: Path, post: dict) -> str:
    """Download the post's image into images/ unless it's there already; returns its path in the dataset."""
    k = annotations.key(post)
    for ext in EXTS:
        if (folder / "images" / f"{k}{ext}").is_file():
            return f"images/{k}{ext}"
    att = annotations.single_image(post)
    data = _download(att.get("full") or att["thumb"])
    path = folder / "images" / f"{k}{_image_ext(data)}"
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return f"images/{path.name}"


def _download(url: str, attempts: int = 3) -> bytes:
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(1 + attempt)


def _image_ext(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:4] == b"GIF8":
        return ".gif"
    raise ValueError("the download is not an image")
