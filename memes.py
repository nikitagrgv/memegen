"""Making a meme from a bake's posts and saving it to output/; used by the combinator and the poster.

    b = bake.load(key)
    base, donors = b.random_meme()
    meme = memes.create(b, base, list(range(len(donors))), donors)   # {"file", "url", "recipe"}

The images are downloaded from VK, as a server would (a bake with debug data uses a dataset's local copy
if the annotator kept one). Saved are output/<time>-<base post>.jpg and a .json recipe next to it: which
posts and blocks went in.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

import annotations
import bake
import blacklist
import compose
import imgutil

OUTPUT = Path(__file__).parent / "output"


def create(b: bake.Bake, base: int, blocks: list[int], donors: list[tuple[int, int]], margin: dict | None = None,
           donors_from: bake.Bake | None = None) -> dict:
    """base: the base post; blocks: its blocks to replace; donors: a (post, block) for each of them, all as
    numbered in the bake; margin: around the donors' text (compose.MARGIN); donors_from: the bake the donors
    are of, if not the same one → saves the meme, returns {"file", "url" (as the apps serve it), "recipe"}.
    ValueError for bad input, or a post that is blacklisted as what it's used for (blacklist.py)."""
    margin, pool = compose.check_margin(margin), b if donors_from is None else donors_from
    if len(donors) != len(blocks):
        raise ValueError(f"{len(blocks)} blocks to replace need {len(blocks)} donors, not {len(donors)}")
    for of, p, ids in [(b, base, blocks)] + [(pool, p, [j]) for p, j in donors]:
        if not isinstance(p, int) or not 0 <= p < len(of):
            raise ValueError(f"No post {p!r} in the bake")
        if not all(isinstance(i, int) and 0 <= i < of.block_count(p) for i in ids):
            raise ValueError(f"Post {p} of the bake has no block {ids}")
    if not blocks or len(set(blocks)) != len(blocks):
        raise ValueError("Bad list of base blocks to replace")

    entry, found = b.entry(base), [pool.entry(p) for p, _ in donors]
    for role, used in (("base", [entry]), ("donor", found)):
        banned = blacklist.load(role)
        for e in used:
            if e["key"] in banned:
                raise ValueError(f"Post {e['key']} is blacklisted as a {role}")
    with ThreadPoolExecutor(8) as ex:  # all the downloads at once
        base_img, *donor_imgs = ex.map(post_image, [entry] + found)
    meme = compose.make_meme(base_img, entry, blocks, [(img, e, j) for img, e, (_, j) in zip(donor_imgs, found, donors)], margin)

    OUTPUT.mkdir(exist_ok=True)
    stem = f"{time.strftime('%Y%m%d-%H%M%S')}-{entry['key']}"
    n = 1
    while (OUTPUT / f"{stem}.jpg").exists():
        n += 1
        stem = f"{stem.rsplit('~', 1)[0]}~{n}"
    imgutil.write_jpeg(OUTPUT / f"{stem}.jpg", meme)
    recipe = {  # block ids as in the bake: a post's text blocks, top to bottom
        "created_at": int(time.time()),
        "bake": b.key,
        "donor_bake": pool.key,
        "base": {"post": base, "dataset": entry["dataset"], "key": entry["key"], "blocks": blocks},
        "donors": [{"post": p, "dataset": e["dataset"], "key": e["key"], "block": j} for (p, j), e in zip(donors, found)],
        "margin": margin,
    }
    (OUTPUT / f"{stem}.json").write_text(json.dumps(recipe, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"Created output/{stem}.jpg")
    return {"file": f"{stem}.jpg", "url": f"/output/{urllib.parse.quote(stem)}.jpg", "recipe": recipe}


def saved() -> list[str]:
    """The files of the memes made so far, the newest first."""
    return sorted((p.name for p in OUTPUT.glob("*.jpg") if re.fullmatch(r"\d{8}-\d{6}-[\w.~-]+\.jpg", p.name)), reverse=True)


def recipe(file: str) -> dict | None:
    """What a meme is made of, as create() saved it; None if that's gone or broken."""
    try:
        r = json.loads((OUTPUT / file).with_suffix(".json").read_text("utf-8"))
        return r if all(isinstance(p["key"], str) for p in [r["base"], *r["donors"]]) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def made_of(file: str) -> dict[str, list[str]] | None:
    """The posts a meme is made of, by its recipe: key → what it was used as, "base", "donor 1", …; the donors are in the
    order of the text blocks they replaced. None if the recipe is gone."""
    r = recipe(file)
    if not r:
        return None
    used = {r["base"]["key"]: ["base"]}
    for n, d in enumerate(r["donors"], 1):
        used.setdefault(d["key"], []).append(f"donor {n}")
    return used


def made_of_banned(files: list[str] | None = None) -> list[dict]:
    """The memes in output/ made of posts that are blacklisted as what they were used as, the newest first; files: look only
    at these. → [{"file", "banned": as what, e.g. ["base", "donor 2"]}]. One whose recipe is gone still has its base in its name."""
    lists, out = {role: set(blacklist.load(role)) for role in blacklist.FILES}, []
    only = None if files is None else set(files)
    for file in saved() if any(lists.values()) else ():
        if only is not None and file not in only:
            continue
        used = made_of(file)
        if used is None:
            try:
                used = {blacklist.post_key(file): ["base"]}
            except ValueError:  # named by hand
                continue
        bad = [u for key, uses in used.items() for u in uses if key in lists[u.split()[0]]]
        if bad:
            out.append({"file": file, "banned": bad})
    return out


def delete(file: str) -> None:
    """Delete a meme and its recipe."""
    (OUTPUT / file).unlink(missing_ok=True)
    (OUTPUT / file).with_suffix(".json").unlink(missing_ok=True)


def served_image(path: str) -> Path | None:
    """The meme at an app's address /output/<file>.jpg; None if it isn't such an address."""
    name = urllib.parse.unquote(path.removeprefix("/output/"))
    return OUTPUT / name if path.startswith("/output/") and re.fullmatch(r"[\w.~-]+\.jpg", name) else None


_cache: OrderedDict[str, bytes] = OrderedDict()  # downloaded images, the most recently used last
_cache_lock = threading.Lock()
CACHE_SIZE = 64


def post_image(entry: dict) -> np.ndarray:
    """A baked post's image (Bake.entry()): downloaded from its url, or the dataset's local copy if the
    bake has debug data and the annotator kept one; scaled to the size its boxes are for, should VK
    send another size."""
    path = annotations.local_image(entry["dataset"], entry) if entry.get("image") else None
    if path:
        img = imgutil.read_image(path)
    else:
        url = entry["url"]
        with _cache_lock:
            data = _cache.get(url)
            if data:
                _cache.move_to_end(url)
        if data is None:
            data = imgutil.download(url)
            with _cache_lock:
                _cache[url] = data
                while len(_cache) > CACHE_SIZE:
                    _cache.popitem(last=False)
        img = imgutil.decode(data)
    if img.shape[:2] != (entry["h"], entry["w"]):
        img = cv2.resize(img, (entry["w"], entry["h"]), interpolation=cv2.INTER_AREA)
    return img
