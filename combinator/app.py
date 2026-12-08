"""Combinator: makes memes by hand (or by dice) from annotated posts of one or more datasets: a base post
whose text blocks are covered with text blocks of other posts, the "text donors".

Run from the project root:
    python -m combinator                    → serves http://127.0.0.1:8767 and opens it in the browser
    python -m combinator --port 9000 --no-browser

Only posts the annotator processed and that pass validation (settings.py) are used. Their images are
taken from the dataset folder when the annotator kept them, else downloaded from VK. Memes are saved
to output/<time>-<base post>.jpg, with a .json recipe next to each (which posts and blocks went in).
"""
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
import compose
import datasets
import imgutil
import settings
from webui.server import AppHandler, image_src, serve

OUTPUT = Path(__file__).resolve().parent.parent / "output"


class Handler(AppHandler):
    static_dir = Path(__file__).parent / "static"

    def get(self, path, query):
        if path == "/api/pool":
            return self._pool([n for n in query.get("names", "").split(",") if n.strip()])
        if path.startswith("/output/"):
            name = urllib.parse.unquote(path[len("/output/"):])
            return re.fullmatch(r"[\w.-]+\.jpg", name) is not None and self.send_file(OUTPUT / name, cache=True)
        return False

    def post(self, path, body):
        if path == "/api/create":
            try:
                return self.send_json(200, create(body))
            except (ValueError, KeyError, TypeError, FileNotFoundError) as e:
                return self.send_json(400, {"error": str(e)})
        return False

    def _pool(self, names: list[str]):
        """The usable posts of these datasets (dataset names can't contain commas)."""
        cfg, posts, stats = settings.load(), [], {}
        for name in names:
            try:
                ds = datasets.load(name)
            except FileNotFoundError as e:
                return self.send_json(404, {"error": str(e)})
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            entries, annotated, usable = annotations.load(ds.name), 0, 0
            for p in ds.posts:
                e = entries.get(annotations.key(p))
                if not e:
                    continue
                annotated += 1
                c = annotations.check(e, cfg)
                if c["problem"]:
                    continue
                usable += 1
                posts.append({"ds": ds.name, "key": annotations.key(p), "owner_id": p["owner_id"], "id": p["id"],
                              "date": p["date"], "likes": p["likes"], "src": image_src(ds.name, e, p),
                              "w": e["w"], "h": e["h"],
                              "blocks": [{"box": b["box"], "text": b["text"]} for b in e["blocks"]],
                              "kinds": c["kinds"], "texts": c["texts"]})
            stats[ds.name] = {"posts": len(ds.posts), "annotated": annotated, "usable": usable}
        return self.send_json(200, {"settings": cfg, "datasets": stats, "posts": posts})


def create(req: dict) -> dict:
    """{"base": {"ds", "key"}, "blocks": [base block ids to replace], "donors": [{"ds", "key", "block"}]}
    → saves the meme to output/ and returns {"file", "url", "recipe"}."""
    blocks, donors = list(req["blocks"]), list(req["donors"])
    if len(donors) != len(blocks):
        raise ValueError(f"{len(blocks)} blocks to replace need {len(blocks)} donors, not {len(donors)}")
    entries: dict[str, dict] = {}

    def entry(ref: dict) -> tuple[str, dict]:
        name = datasets.load_meta(ref["ds"])["name"]
        if name not in entries:
            entries[name] = annotations.load(name)
        e = entries[name].get(ref["key"])
        if not e or "error" in e:
            raise ValueError(f"{name}/{ref['key']} has no text blocks found")
        return name, e

    (base_ds, base), found = entry(req["base"]), [entry(d) for d in donors]
    if not blocks or len(set(blocks)) != len(blocks) or not all(isinstance(i, int) and 0 <= i < len(base["blocks"]) for i in blocks):
        raise ValueError("Bad list of base blocks to replace")
    for d, (name, e) in zip(donors, found):
        if not isinstance(d["block"], int) or not 0 <= d["block"] < len(e["blocks"]):
            raise ValueError(f"{name}/{d['key']} has no block {d['block']}")

    refs = [(base_ds, req["base"]["key"], base)] + [(name, d["key"], e) for d, (name, e) in zip(donors, found)]
    with ThreadPoolExecutor(8) as ex:  # images not kept on disk are downloaded: all at once
        base_img, *donor_imgs = ex.map(lambda r: post_image(*r), refs)
    loaded = [(img, e, d["block"], name) for img, d, (name, e) in zip(donor_imgs, donors, found)]

    meme = compose.make_meme(base_img, base, blocks, [(img, e, j) for img, e, j, _ in loaded])
    OUTPUT.mkdir(exist_ok=True)
    stem = f"{time.strftime('%Y%m%d-%H%M%S')}-{req['base']['key']}"
    n = 1
    while (OUTPUT / f"{stem}.jpg").exists():
        n += 1
        stem = f"{stem.rsplit('~', 1)[0]}~{n}"
    imgutil.write_jpeg(OUTPUT / f"{stem}.jpg", meme)
    recipe = {
        "created_at": int(time.time()),
        "base": {"dataset": base_ds, "key": req["base"]["key"], "blocks": blocks},
        "donors": [{"dataset": name, "key": d["key"], "block": j} for d, (_, _, j, name) in zip(donors, loaded)],
    }
    (OUTPUT / f"{stem}.json").write_text(json.dumps(recipe, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"Created output/{stem}.jpg")
    return {"file": f"{stem}.jpg", "url": f"/output/{urllib.parse.quote(stem)}.jpg", "recipe": recipe}


_cache: OrderedDict[str, bytes] = OrderedDict()  # downloaded images, the most recently used last
_cache_lock = threading.Lock()
CACHE_SIZE = 64


def post_image(name: str, key: str, entry: dict) -> np.ndarray:
    """The post's image: the dataset's local copy if the annotator kept one, else downloaded from VK
    (and scaled to the size its text boxes were found on, should VK send another size)."""
    path = annotations.local_image(name, entry)
    if path:
        return imgutil.read_image(path)
    url = annotations.image_url(entry) or _old_entry_urls(name).get(key)
    if not url:
        raise ValueError(f"{name}/{key}: no local image and no address to download it from")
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


_urls: dict[str, tuple[float, dict]] = {}  # dataset → (posts.json mtime, {post key: image url})


def _old_entry_urls(name: str) -> dict:
    """Image addresses from the posts, for entries made before "url" was stored (the annotator's next
    run adds it). Read once per dataset, not for every image."""
    mtime = (datasets.folder(name) / datasets.POSTS).stat().st_mtime
    with _cache_lock:
        if name not in _urls or _urls[name][0] != mtime:
            _urls[name] = (mtime, {annotations.key(p): annotations.image_url({}, p)
                                   for p in datasets.load(name).posts if annotations.single_image(p)})
        return _urls[name][1]


def main() -> None:
    serve(Handler, "Memebot combinator", 8767)


if __name__ == "__main__":
    main()
