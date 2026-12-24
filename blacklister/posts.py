"""The posts to find and ban: those of all the datasets that the annotator has processed (annotations.py).

    index = posts.load()              # reads the datasets, once until something in them changes
    index.get("-1_23")                # a post, see _read(); one that isn't in the datasets too, without a picture
    index.search("когда сервер")      # those with these words on the picture that memes can be made of
    index.same("-1_23")               # the others with the same text, likely the same picture

Only annotations.json is read: it has the text and the image's address, and posts.json files are big.
"""
from __future__ import annotations

import re
import threading

import annotations
import bake
import datasets
import settings
import watermark

_SEPARATOR = re.compile(r"[\W_]+")
_loading = threading.Lock()
_read_before: dict[str, tuple[tuple, dict]] = {}  # dataset → (what it was read from, its posts)
_index: Index | None = None


class Index:
    def __init__(self, sets: list[dict]):
        self.sets = sets                    # the datasets' posts, as they are in _read_before
        self.posts: dict[str, dict] = {}    # a post that's in two datasets is one post
        self.by_text: dict[str, list[str]] = {}
        for posts in sets:
            for key, p in posts.items():
                self.posts.setdefault(key, p)
        for key, p in self.posts.items():
            if p["same"]:
                self.by_text.setdefault(p["same"], []).append(key)

    def get(self, key: str) -> dict:
        return self.posts.get(key) or _post(key)

    def search(self, query: str, among: list[dict] | None = None) -> list[dict]:
        """The posts with all these words, or parts of words; those that have them just so, one after another, first.
        among: the posts to look through, by default all that can be used for memes. No words: all of them."""
        if among is None:
            among = [p for p in self.posts.values() if not p["problem"]]
        if not query.strip():
            return among
        phrase = plain(query)
        words = phrase.split()
        found = [p for p in among if all(w in p["plain"] for w in words)] if words else []
        return sorted(found, key=lambda p: phrase not in p["plain"])

    def same(self, key: str) -> list[dict]:
        """The other usable posts with the same text on the picture. Compared as the bake's "skip duplicates"
        does, but watermarks and noise never count, and ё is the same as е."""
        return [self.posts[k] for k in self.by_text.get(self.get(key)["same"], ()) if k != key]


def plain(text: str) -> str:
    """The text's words in lower case with nothing but spaces between, to compare; ё is often read as е."""
    return _SEPARATOR.sub(" ", text.casefold().replace("ё", "е")).strip()


def load() -> Index:
    global _index
    cfg = settings.load()
    with _loading:
        sets = []
        for name in datasets.names():
            try:
                st = (datasets.folder(name) / annotations.FILE).stat()
            except FileNotFoundError:
                continue  # not annotated yet
            stamp = (st.st_size, st.st_mtime_ns, cfg)
            if name not in _read_before or _read_before[name][0] != stamp:
                _read_before[name] = stamp, _read(name, cfg)
            sets.append(_read_before[name][1])
        if _index is None or [id(s) for s in sets] != [id(s) for s in _index.sets]:
            _index = Index(sets)
        return _index


def _post(key: str, **more) -> dict:
    owner_id, post_id = map(int, key.split("_"))
    return {"key": key, "owner_id": owner_id, "id": post_id, "ds": None, "texts": [], "problem": None, "plain": "", "same": None, **more}


def _read(name: str, cfg: dict) -> dict[str, dict]:
    """{key: {"key", "owner_id", "id", "ds": its dataset (None: it isn't in any), "url", "image", "w", "h": as in its
    annotation, "texts": of its text blocks, "problem": why no memes are made of it, or None, "plain": the texts to search in,
    "same": equal for posts with the same texts, None if there's too little text to tell, or a problem}}"""
    out = {}
    for key, e in annotations.load(name).items():
        c = annotations.check(e, cfg)
        blocks = [e["blocks"][i] for i in c["texts"]]
        texts = [b["text"] for b in blocks]
        same = None if c["problem"] else bake.same_text(
            [plain(b["text"]) for b in blocks if not (watermark.is_watermark(b, e) or watermark.is_noise(b))])
        out[key] = _post(key, ds=name, problem=c["problem"], texts=texts, plain=plain(" ".join(texts)), same=same,
                         **{k: e[k] for k in ("url", "image", "w", "h") if k in e})
    return out
