"""Text found on the posts' images: data/<dataset>/annotations.json, made by the annotator.

    import annotations, datasets, settings
    entries = annotations.load("memes")           # {post key: entry}
    cfg = settings.load()
    for post in datasets.load("memes").posts:
        entry = entries.get(annotations.key(post))
        if entry and not annotations.check(entry, cfg)["problem"]:
            ...                                   # a post that can be used to make memes

Only posts with exactly one image are annotated (see single_image()). The images of usable posts
may be kept in data/<dataset>/images/ (an annotator option); the others are only on VK.
Posts that turned out not usable keep their entry, so they aren't downloaded again.

annotations.json: {"format": 1, "detector": {models used}, "posts": {"<owner_id>_<id>": entry}}
An entry:
    url      where the image is on the web (VK)
    image    its local copy inside the dataset folder, e.g. "images/-123_456.jpg", if it's kept
    w, h     its size in pixels
    lines    text lines found: {"box": [x0, y0, x1, y1], "text": what was read, "score": 0..1}
    blocks   the lines grouped into text blocks, top to bottom; a caption of several lines is one block:
             {"box": [x0, y0, x1, y1], "lines": [line indices], "text": the lines' text, "score": their mean}
    error    instead of all the above, when the image couldn't be downloaded or read
Boxes are in image pixels; x1 and y1 are exclusive.

check() validates an entry with the settings (settings.py): which blocks are real text, and
whether the post can be used.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import datasets

FILE = "annotations.json"
FORMAT = 1
_LETTER = re.compile(r"[^\W\d_]")  # a letter of any alphabet


def key(post: dict) -> str:
    return f"{post['owner_id']}_{post['id']}"


def single_image(post: dict) -> dict | None:
    """The post's only photo attachment; None when it has no photo, several, or a video etc. next to it.
    A repost counts with the attachments of the original post."""
    atts = (post.get("atts") or []) + ((post.get("repost") or {}).get("atts") or [])
    visual = [a for a in atts if a.get("t") in ("photo", "video", "album") or (a.get("t") == "doc" and a.get("thumb"))]
    if len(visual) == 1 and visual[0]["t"] == "photo" and (visual[0].get("full") or visual[0].get("thumb")):
        return visual[0]
    return None


def photo_url(att: dict) -> str:
    return att.get("full") or att["thumb"]


def image_url(entry: dict, post: dict | None = None) -> str | None:
    """The image's web address. Entries made before "url" was stored get it from their post."""
    if entry.get("url"):
        return entry["url"]
    att = single_image(post) if post else None
    return photo_url(att) if att else None


def local_image(name: str, entry: dict) -> Path | None:
    """The image's local copy, if it is kept."""
    path = datasets.folder(name) / entry["image"] if entry.get("image") else None
    return path if path and path.is_file() else None


def load(name: str) -> dict:
    """{post key: entry} of the dataset; empty if it wasn't annotated yet."""
    try:
        doc = json.loads((datasets.folder(name) / FILE).read_text("utf-8"))
    except FileNotFoundError:
        return {}
    return doc.get("posts", {})


def save(name: str, entries: dict, detector: dict) -> None:
    path = datasets.folder(name) / FILE
    head = json.dumps({"format": FORMAT, "detector": detector}, ensure_ascii=False)[:-1]
    body = ",\n".join(f"{json.dumps(k)}: {json.dumps(e, ensure_ascii=False)}" for k, e in entries.items())
    tmp = path.with_name(FILE + ".tmp")
    tmp.write_text(f'{head}, "posts": {{\n{body}\n}}}}\n', "utf-8")  # one post per line
    os.replace(tmp, path)


def block_kind(block: dict, w: int, h: int, cfg: dict) -> str:
    """"text", "junk" (no real letters, or read badly) or "watermark" (small, at the top or bottom edge;
    small labels at the sides are usually part of the meme)."""
    x0, y0, x1, y1 = block["box"]
    area = (x1 - x0) * (y1 - y0) / (w * h) * 100
    margin = 0.03 * min(w, h)
    if (y0 <= margin or y1 >= h - margin) and area < cfg["watermark_area"]:
        return "watermark"
    if len(_LETTER.findall(block["text"])) < cfg["min_letters"] or block["score"] < cfg["min_score"]:
        return "junk"
    return "text"


def check(entry: dict, cfg: dict) -> dict:
    """{"kinds": per block "text" | "junk" | "watermark", "texts": indices of the "text" blocks,
    "problem": None when the post can be used to make memes, else why it can't}"""
    if "error" in entry:
        return {"kinds": [], "texts": [], "problem": f"failed: {entry['error']}"}
    kinds = [block_kind(b, entry["w"], entry["h"], cfg) for b in entry["blocks"]]
    texts = [i for i, k in enumerate(kinds) if k == "text"]
    problem = ("no text" if not texts
               else f"{len(texts)} text blocks, max {cfg['max_blocks']}" if len(texts) > cfg["max_blocks"]
               else None)
    return {"kinds": kinds, "texts": texts, "problem": problem}
