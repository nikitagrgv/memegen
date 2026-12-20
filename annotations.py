"""Text found on the posts' images: data/<dataset>/annotations.json, made by the annotator.

    import annotations, datasets, settings
    entries = annotations.load("memes")           # {post key: entry}
    cfg = settings.load()
    for post in datasets.load("memes").posts:
        entry = entries.get(annotations.key(post))
        if entry and not annotations.check(entry, cfg)["problem"]:
            ...                                   # a post that can be used to make memes

Only posts with exactly one image are annotated (see single_image(); why_not_single() tells why a
post isn't). The images of usable posts may be kept in data/<dataset>/images/ (an annotator option);
the others are only on VK. Posts that turned out not usable keep their entry, so they aren't
downloaded again. Posts whose image failed are tried again only for the kinds of errors chosen
(annotator/process.py: by default timeouts and the like, not 404s).

annotations.json: {"format": 1, "detector": {models used}, "posts": {"<owner_id>_<id>": entry}}
An entry:
    url      where the image is on the web (VK)
    image    its local copy inside the dataset folder, e.g. "images/-123_456.jpg", if it's kept
    w, h     its size in pixels
    lines    text lines found: {"box": [x0, y0, x1, y1], "text": what was read, "score": 0..1}
    blocks   the lines grouped into text blocks, top to bottom; a caption of several lines is one block:
             {"box": [x0, y0, x1, y1], "lines": [line indices], "text": the lines' text, "score": their mean}
    fitted   true: the boxes are right around the letters, with no margin (annotator/tighten.py). Entries
             from before that have the detector's loose boxes, until the annotator's next run fits them
    error    instead of all the above, when the image couldn't be downloaded or read
    kind     with error: what kind of failure, imgutil.error_kind(): "not_found" (404), "refused" (403 etc.),
             "not_image", "temporary" (timeouts, network) or "other"
Boxes are in image pixels; x1 and y1 are exclusive.

check() validates an entry with the settings (settings.py): which blocks are real text, and
whether the post can be used.

Reasons a post isn't used, as codes (the pages show them):
    not annotated:  "no_image", "several" (images or videos), "video", "album", "gif" (or another document)
    by check():     "no_text", "blocks" (too many), "area" (text covers too much), or the error's kind
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

import datasets

FILE = "annotations.json"
FORMAT = 1
_LETTER = re.compile(r"[^\W\d_]")  # a letter of any alphabet


def key(post: dict) -> str:
    return f"{post['owner_id']}_{post['id']}"


def _visual(post: dict) -> list[dict]:
    """The post's photos, videos, albums and GIFs. A repost counts with the attachments of the original post."""
    atts = (post.get("atts") or []) + ((post.get("repost") or {}).get("atts") or [])
    return [a for a in atts if a.get("t") in ("photo", "video", "album") or (a.get("t") == "doc" and a.get("thumb"))]


def single_image(post: dict) -> dict | None:
    """The post's only photo attachment; None when it has no photo, several, or a video etc. next to it."""
    visual = _visual(post)
    if len(visual) == 1 and visual[0]["t"] == "photo" and (visual[0].get("full") or visual[0].get("thumb")):
        return visual[0]
    return None


def why_not_single(post: dict) -> str | None:
    """Why single_image() is None: "no_image", "several", "video", "album" or "gif"; None if it isn't."""
    visual = _visual(post)
    if len(visual) > 1:
        return "several"
    if not visual:
        return "no_image"
    t = visual[0]["t"]
    if t == "photo":
        return None if single_image(post) else "no_image"
    return "gif" if t == "doc" else t  # "video", "album"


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


def covered_area(boxes: list) -> int:
    """Pixels covered by the boxes [x0, y0, x1, y1]; where they overlap, counted once."""
    xs = sorted({x for b in boxes for x in (b[0], b[2])})
    area = 0
    for xa, xb in zip(xs, xs[1:]):  # a vertical strip: add up the union of the boxes' spans in it
        end = covered = 0
        for y0, y1 in sorted((b[1], b[3]) for b in boxes if b[0] <= xa and b[2] >= xb):
            if y1 > end:
                covered += y1 - max(y0, end)
                end = y1
        area += covered * (xb - xa)
    return area


def check(entry: dict, cfg: dict) -> dict:
    """{"kinds": per block "text" | "junk" | "watermark", "texts": indices of the "text" blocks,
    "text_area": % of the image the text blocks cover,
    "problem": None when the post can be used to make memes, else why it can't,
    "reason": the problem's code (see above), or None}"""
    if "error" in entry:
        return {"kinds": [], "texts": [], "text_area": 0.0, "reason": entry.get("kind", "other"),
                "problem": f"failed: {entry['error']}"}
    kinds = [block_kind(b, entry["w"], entry["h"], cfg) for b in entry["blocks"]]
    texts = [i for i, k in enumerate(kinds) if k == "text"]
    area = covered_area([entry["blocks"][i]["box"] for i in texts]) / (entry["w"] * entry["h"]) * 100
    reason, problem = (
        ("no_text", "no text") if not texts
        else ("blocks", f"{len(texts)} text blocks, max {cfg['max_blocks']}") if len(texts) > cfg["max_blocks"]
        # rounded up, so 50.2% doesn't read as "50%, max 50%"
        else ("area", f"text covers {math.ceil(area)}% of the image, max {cfg['max_text_area']:g}%")
        if area > cfg["max_text_area"]
        else (None, None))
    return {"kinds": kinds, "texts": texts, "text_area": round(area, 1), "reason": reason, "problem": problem}
