"""Annotating a dataset: find the text on the images of its single-image posts.

Each image is downloaded into memory, the text on it found and validated (settings.py). A copy is
written to data/<dataset>/images/ only for usable posts, and only with keep_images. Every post keeps
its entry in annotations.json, so the next run skips it, usable or not (failed downloads are retried).
Results are saved every few seconds: a stopped run keeps what it did.
"""
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import annotations
import datasets
import imgutil
import settings
from annotator.detect import INFO, Detector

DOWNLOAD_WORKERS = 6
AHEAD = 12       # images downloaded ahead of the detector: more would only fill the memory
SAVE_EVERY = 10  # seconds
EXTS = (".jpg", ".png", ".webp", ".gif")


def run(name: str, redo: bool = False, keep_images: bool = True,
        status=print, progress=lambda done, total: None) -> dict:
    """redo: find the text again on posts that already have results.
    An exception from progress() (e.g. the page went away) stops the run; what was done is saved."""
    ds = datasets.load(name)
    folder = datasets.folder(ds.name)
    entries, cfg = annotations.load(ds.name), settings.load()
    posts = {annotations.key(p): p for p in ds.posts if annotations.single_image(p)}
    for k, e in entries.items():  # entries from before "url" was stored
        if "url" not in e and k in posts:
            e["url"] = annotations.image_url(e, posts[k])

    todo = [p for k, p in posts.items() if redo or k not in entries or "error" in entries[k]]
    done = failed = 0
    if todo:
        status("Loading the text detector…")
        detector = Detector(status)
        status("Downloading images…")
        saved_at = time.time()
        ex = ThreadPoolExecutor(DOWNLOAD_WORKERS)
        queue, rest = deque(), iter(todo)
        try:
            while True:
                while len(queue) < AHEAD and (p := next(rest, None)):
                    queue.append((p, ex.submit(_image_bytes, folder, p)))
                if not queue:
                    break
                post, f = queue.popleft()
                k = annotations.key(post)
                try:
                    data, rel = f.result()
                    img = imgutil.decode(data)
                    e = {"url": annotations.image_url({}, post), "w": img.shape[1], "h": img.shape[0], **detector(img)}
                    if keep_images and not annotations.check(e, cfg)["problem"]:
                        if not rel:
                            rel = f"images/{k}{imgutil.extension(data)}"
                            (folder / "images").mkdir(exist_ok=True)
                            imgutil.write_bytes(folder / rel, data)
                        e["image"] = rel
                    entries[k] = e
                except Exception as e:  # a bad download or image: recorded on the post, the run goes on
                    entries[k] = {"url": annotations.image_url({}, post), "error": f"{type(e).__name__}: {e}"}
                    failed += 1
                done += 1
                progress(done, len(todo))
                if time.time() - saved_at > SAVE_EVERY:
                    annotations.save(ds.name, entries, INFO)
                    saved_at = time.time()
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
            removed = prune_images(folder, entries, cfg, keep_images, set(posts))
            annotations.save(ds.name, entries, INFO)
    else:
        removed = prune_images(folder, entries, cfg, keep_images, set(posts))
        annotations.save(ds.name, entries, INFO)
    return {"processed": done, "failed": failed, "removed": removed}


def prune_images(folder: Path, entries: dict, cfg: dict, keep_images: bool, post_keys: set = frozenset()) -> int:
    """Make images/ hold just the copies wanted: those of usable posts, and only with keep_images.
    Copies of posts in post_keys that aren't processed yet stay too (a stopped run downloaded them; the
    next one uses them). Everything else is deleted; returns how many files."""
    wanted = set()
    for e in entries.values():
        if not e.get("image"):
            continue
        if keep_images and not annotations.check(e, cfg)["problem"] and (folder / e["image"]).is_file():
            wanted.add(Path(e["image"]).name)
        else:
            del e["image"]
    images = folder / "images"
    if not images.is_dir():
        return 0
    removed = 0
    for f in images.iterdir():
        unprocessed = f.suffix in EXTS and f.stem in post_keys and f.stem not in entries
        if f.is_file() and f.name not in wanted and not (keep_images and unprocessed):
            f.unlink()
            removed += 1
    if not any(images.iterdir()):
        images.rmdir()
    return removed


def _image_bytes(folder: Path, post: dict) -> tuple[bytes, str | None]:
    """The post's image: the local copy if there is one (and its path in the dataset), else downloaded."""
    k = annotations.key(post)
    for ext in EXTS:
        path = folder / "images" / f"{k}{ext}"
        if path.is_file():
            return path.read_bytes(), f"images/{k}{ext}"
    return imgutil.download(annotations.image_url({}, post)), None
