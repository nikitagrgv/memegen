"""Annotating datasets: find the text on the images of their single-image posts.

Each image is downloaded into memory, the text on it found and validated (settings.py). A copy is
written to data/<dataset>/images/ only for usable posts, and only with keep_images. Every post keeps
its entry in annotations.json, so the next run skips it, usable or not. A post whose image failed is
tried again only for the kinds of errors in retry (by default timeouts and the like, not 404s), or when
its image address changed (the dataset was fetched again). Entries from before the boxes were fitted to the
letters (no "fitted") get just that done, without looking for the text again.
Results are saved every few seconds: a stopped run keeps what it did.

A dataset's posts are done newest first, or in another order (ordering.py): that matters when a run is
stopped before the end, e.g. "random" then leaves a fair sample of the posts, and "likes" the best ones.
Several datasets are done in turns, one image of each (round robin), so all of them move on at once.
Downloads and text detection are separate thread pools working at the same time: images are
downloaded a few ahead of the detectors, so both the network and the CPU are kept busy.
"""
import os
import queue
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import annotations
import datasets
import imgutil
import ordering
import settings
from annotator.detect import INFO, Detector, fit_boxes

# One detector doesn't use all the cores on images this small: several, each on a couple of threads, do.
# On 6 cores / 12 threads: 1 detector 1.3 images/s, 3 detectors × 2 threads 3.0 images/s, more detectors
# are slower again. Processes instead of threads are no faster: the time is spent in ONNX Runtime, not Python.
DETECT_THREADS = 2
DETECT_WORKERS = max(1, (os.cpu_count() or 4) // (2 * DETECT_THREADS))  # os.cpu_count() counts each core twice
DOWNLOAD_WORKERS = 6
AHEAD = DOWNLOAD_WORKERS + 2 * DETECT_WORKERS  # images in the works: more would only fill the memory
SAVE_EVERY = 10  # seconds
RETRY = frozenset({"temporary", "other"})  # kinds of failed posts tried again (imgutil.error_kind)
EXTS = (".jpg", ".png", ".webp", ".gif")


class Job:
    """One dataset of a run: its posts to do, and its annotations."""

    def __init__(self, name: str, redo: bool, retry: frozenset, order: dict | None = None):
        ds = datasets.load(name)
        self.name, self.folder = ds.name, datasets.folder(ds.name)
        self.entries = annotations.load(ds.name)
        self.posts = {annotations.key(p): p for p in ordering.arrange(ds.posts, order) if annotations.single_image(p)}
        for k, e in self.entries.items():  # entries from before "url" was stored
            if "url" not in e and k in self.posts:
                e["url"] = annotations.image_url(e, self.posts[k])
        self.todo = [p for k, p in self.posts.items() if redo or self._again(self.entries.get(k), p, retry)]
        self.processed = self.failed = 0
        self.changed = False

    @staticmethod
    def _again(entry: dict | None, post: dict, retry: frozenset) -> bool:
        """Is the post to be processed (again)? One with loose boxes is; a failed one if its kind of error is
        to be retried."""
        if not entry or "error" not in entry:
            return not entry or loose(entry)
        return entry.get("kind", "other") in retry or entry.get("url") != annotations.image_url({}, post)

    def add(self, post: dict, entry: dict) -> None:
        self.entries[annotations.key(post)] = entry
        self.processed += 1
        self.failed += "error" in entry
        self.changed = True

    def keep(self) -> None:
        """A post that failed this time, but whose earlier entry stays."""
        self.processed += 1
        self.failed += 1

    def save(self) -> None:
        annotations.save(self.name, self.entries, INFO)
        self.changed = False

    def result(self, removed: int) -> dict:
        return {"processed": self.processed, "failed": self.failed, "removed": removed}


def loose(entry: dict) -> bool:
    """Is there text whose boxes aren't fitted to the letters yet?"""
    return bool(entry.get("lines")) and not entry.get("fitted")


def run(names: list[str] | str, redo: bool = False, retry=RETRY, keep_images: bool = True,
        order: dict | None = None, status=print, progress=lambda done, total: None) -> dict:
    """Annotate the datasets, in turns. redo: find the text again on posts that already have results.
    retry: the kinds of errors (imgutil.ERROR_KINDS) of failed posts to try again.
    order: which posts of a dataset first, see ordering.py; newest first by default.
    An exception from progress() (e.g. the page went away) stops the run; what was done is saved.
    → {"processed", "failed", "removed": totals, "datasets": {name: the same for that dataset}}"""
    jobs: dict[str, Job] = {}
    for name in [names] if isinstance(names, str) else names:
        status(f"Loading “{name}”…")
        job = Job(name, redo, frozenset(retry), order)
        jobs.setdefault(job.name, job)  # the same dataset named twice is done once
    cfg = settings.load()
    todo = round_robin([[(job, p) for p in job.todo] for job in jobs.values()])
    try:
        if todo:
            _annotate(list(jobs.values()), todo, cfg, redo, keep_images, status, progress)
    finally:
        removed = {}
        for job in jobs.values():
            removed[job.name] = prune_images(job.folder, job.entries, cfg, keep_images, set(job.posts))
            job.save()
    per_ds = {name: job.result(removed[name]) for name, job in jobs.items()}
    return {**{k: sum(r[k] for r in per_ds.values()) for k in ("processed", "failed", "removed")}, "datasets": per_ds}


def _annotate(jobs: list[Job], todo: list[tuple[Job, dict]], cfg: dict, redo: bool, keep_images: bool,
              status, progress) -> None:
    status("Loading the text detector…")
    detectors = queue.SimpleQueue()  # one per detection thread
    for _ in range(DETECT_WORKERS):
        detectors.put(Detector(status, threads=DETECT_THREADS))
    status("Downloading images…")
    download_pool, detect_pool = ThreadPoolExecutor(DOWNLOAD_WORKERS), ThreadPoolExecutor(DETECT_WORKERS)
    pending = {}  # future → (job, post, image bytes and local path once downloaded)
    rest, done, saved_at = iter(todo), 0, time.time()
    try:
        while True:
            while len(pending) < AHEAD and (item := next(rest, None)):
                job, post = item
                pending[download_pool.submit(_image_bytes, job.folder, post)] = (job, post, None, None)
            if not pending:
                break
            finished, _ = wait(pending, return_when=FIRST_COMPLETED)
            for f in finished:
                job, post, data, rel = pending.pop(f)
                url, old = annotations.image_url({}, post), job.entries.get(annotations.key(post))
                old = old if old and loose(old) and not redo else None  # only its boxes are to be fitted
                try:
                    if data is None:  # downloaded: on to a detector
                        data, rel = f.result()
                        pending[detect_pool.submit(_detect, detectors, data, old)] = (job, post, data, rel)
                        continue
                    entry = {"url": url, **f.result()}
                    if keep_images and not annotations.check(entry, cfg)["problem"]:
                        entry["image"] = rel or _keep(job.folder, annotations.key(post), data)
                except Exception as e:  # a bad download or image: recorded on the post, the run goes on
                    entry = {"url": url, "error": f"{type(e).__name__}: {e}", "kind": imgutil.error_kind(e)}
                if old and entry.get("kind") in RETRY:
                    job.keep()  # it's good, if loose: not given up for a timeout; the next run tries again
                else:
                    job.add(post, entry)
                done += 1
                progress(done, len(todo))
            if time.time() - saved_at > SAVE_EVERY:
                for job in jobs:
                    if job.changed:
                        job.save()
                saved_at = time.time()
    finally:
        download_pool.shutdown(wait=False, cancel_futures=True)
        detect_pool.shutdown(wait=True, cancel_futures=True)  # the images being detected: a second at most


def round_robin(lists: list[list]) -> list:
    """[[a1, a2, a3], [b1], [c1, c2]] → [a1, b1, c1, a2, c2, a3]"""
    return [lst[i] for i in range(max(map(len, lists), default=0)) for lst in lists if i < len(lst)]


def _detect(detectors: queue.SimpleQueue, data: bytes, old: dict | None = None) -> dict:
    """Image bytes → {"w", "h", "lines", "blocks", "fitted"}, with a detector no other thread is using.
    old: the post's entry, if only its boxes are to be fitted."""
    img = imgutil.decode(data)
    if old and img.shape[:2] == (old["h"], old["w"]):  # else VK sends another size now: found again
        return fit_boxes(img, {k: old[k] for k in ("w", "h", "lines", "blocks")})
    detector = detectors.get()
    try:
        return {"w": img.shape[1], "h": img.shape[0], **detector(img)}
    finally:
        detectors.put(detector)


def _keep(folder: Path, key: str, data: bytes) -> str:
    """Save a copy of the image in the dataset; → its path there."""
    rel = f"images/{key}{imgutil.extension(data)}"
    (folder / "images").mkdir(exist_ok=True)
    imgutil.write_bytes(folder / rel, data)
    return rel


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
