"""Baked posts: everything needed to make memes from the usable posts of some datasets, in one compact
binary file. The combinator bakes them and makes its memes from them; a server making memes needs only
this file: no datasets, no annotations, no settings.

    import bake, compose
    info = bake.bake(["memes", "more"], {"max_chars": 80})   # the same input again finds the same file
    b = bake.Bake(info["path"])           # reads only the header, meta and index, not the posts
    base, donors = b.random_meme()        # a post; a (post, block) donor for each block of the base
    entries = [b.entry(base)] + [b.entry(p) for p, _ in donors]   # reads just these posts
    meme = compose.make_meme(base_img, entries[0], list(range(len(donors))),
                             [(img, e, j) for img, e, (_, j) in zip(donor_imgs, entries[1:], donors)])

Base posts and donors may come from two bakes, e.g. of the same datasets with other options:
    base, donors = b.random_meme(donors_from=d)   # the donors are numbered as in d

A post is baked when it passes the annotator's validation (settings.py, annotations.check()) and the
bake options (OPTIONS). Only its text blocks are kept, without watermarks and noise (watermark.py) and too small or too
big ones, numbered 0.. top to bottom as in the annotations: every block of a baked post is one to replace,
and one to give away.

Files: baked/<key>.bake. The key is a hash of the datasets' source files (annotations.json, posts.json),
the options, the validation settings and FORMAT: baking the same input again finds the file instead.

The file, little-endian:
    header  32 bytes: 8s b"MEMEBAKE", u16 FORMAT, u16 flags (DEBUG), u32 posts, u32 blocks,
            u32 meta length, u32 index offset, u32 data offset
    meta    JSON right after the header: what was baked and how (see _bake())
    index   at the index offset; what a server keeps in memory, ~8 bytes a post and 4 a block:
              u32 × (posts + 1)  where each post's record starts in the data; the last one: the data's length
              u32 × (posts + 1)  each post's first block in the block table; the last one: blocks
              u16 × 2 × blocks   the block table: width and height of every block's box, to pick donors
                                 of a similar shape without reading any post
    data    at the data offset, a record per post; only the posts of a meme are read:
              i32 owner_id, u32 id      the post: vk.com/wall{owner_id}_{id}
              u8 dataset                its index in meta["datasets"]
              u16 w, u16 h              the image size the boxes are for (scale the image to it)
              u16 length, utf-8         the image's url
              u8 blocks, each: u16 × 4 box, u8 lines, u16 × 4 box of each line
              with DEBUG only: u32 length, utf-8 JSON {"date", "likes", "texts", "src": the blocks' ids
              in the annotations, "image": local copy in the dataset folder, if kept}
Boxes are [x0, y0, x1, y1] in image pixels, x1 and y1 exclusive, as in annotations.json.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import struct
import threading
import time
from pathlib import Path

import numpy as np

import annotations
import datasets
import settings
import watermark

DIR = Path(__file__).parent / "baked"
EXT = ".bake"
MAGIC = b"MEMEBAKE"
FORMAT = 1  # also part of the key: raise it when what gets baked changes, so old bakes aren't found
DEBUG = 1   # flag: records carry debug data

HEADER = struct.Struct("<8sHHIIIII")  # magic, format, flags, posts, blocks, meta length, index offset, data offset
RECORD = struct.Struct("<iIBHHH")     # owner_id, id, dataset, w, h, url length
BLOCK = struct.Struct("<4HB")         # box, lines
LINE = struct.Struct("<4H")
U32 = struct.Struct("<I")
KEY_RE = re.compile(r"[0-9a-f]{16}")

# Donors are picked among the blocks of the most similar shape: this share of all blocks, at least FIT_MIN.
# The same as in combinator/static/app.js.
FIT_SHARE, FIT_MIN = 0.15, 10
DUP_MIN = 8  # posts are duplicates when their text is the same, and at least this many letters and digits

# name: (default, min, max, label, help), in the order the options apply; min and max are None for on/off options
OPTIONS = {
    "skip_watermarks": (True, None, None, "Skip watermarks and noise",
                        "Text blocks with a group's or an author's name (any with @, ТГ:, ТГК:, vk.com or vk.ru), and those that are "
                        "just likes, dates or times (“54 4,4K 51,2K”, “8 июля 2020, 13:07”), are neither replaced nor used as donors, and "
                        "aren't counted by the limits below. A post with no other text is left out"),
    "min_area": (0.5, 0.0, 100.0, "Min block area, %",
                 "Text blocks that cover less of the image than this are neither replaced nor used as donors, and aren't "
                 "counted by the limits below: usually noise. A post with no other text is left out"),
    "max_area": (100.0, 0.0, 100.0, "Max block area, %",
                 "Text blocks that cover more of the image than this are neither replaced nor used as donors, and aren't "
                 "counted by the limits below. A post with no other text is left out. 100: no limit"),
    "min_chars": (3, 0, 10_000, "Min characters",
                  "A post is left out if one of its text blocks has fewer characters than this (spaces not counted)"),
    "max_chars": (120, 1, 10_000, "Max characters",
                  "A post is left out if one of its text blocks has more characters than this: "
                  "a wall of text gets unreadable in another meme's block"),
    "min_blocks": (1, 1, 50, "Min text blocks", "Posts with fewer text blocks than this are left out"),
    "max_blocks": (4, 1, 50, "Max text blocks",
                   "Posts with more text blocks than this are left out (the annotator's validation limit applies too)"),
    "skip_duplicates": (True, None, None, "Skip duplicates",
                        "Of posts with the same text (a meme reposted by several groups), keep only the most liked one"),
    "debug": (False, None, None, "Debug data",
              "Also store the blocks' text and the posts' date and likes: a bigger file, for the combinator's pages"),
}

# Options that didn't exist at first, at the values that filter nothing: what older bakes were made with. They
# aren't part of the key at these values, so those bakes are still found.
ADDED_LATER = {"skip_watermarks": False, "min_area": 0.0, "max_area": 100.0}

_SPACE = re.compile(r"\s+")
_NOT_ALNUM = re.compile(r"[\W_]+")


def options_spec(options: dict = OPTIONS) -> dict:
    """OPTIONS, or others described the same way, for the apps' pages (optionFields() in base.js)."""
    return {k: {"default": d, "min": lo, "max": hi, "label": label, "help": hlp, "integer": isinstance(d, int)}
            for k, (d, lo, hi, label, hlp) in options.items()}


def check_value(options: dict, name: str, v):
    """The value for one of OPTIONS, or of others described the same way; ValueError for an unknown option or a bad value."""
    if name not in options:
        raise ValueError(f"Unknown option {name!r}")
    default, lo, hi, label, _ = options[name]
    if isinstance(default, bool):
        if not isinstance(v, bool):
            raise ValueError(f"{label} must be on or off")
        return v
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{label} must be a number")
    if isinstance(default, int) and not float(v).is_integer():
        raise ValueError(f"{label} must be a whole number")
    if not lo <= v <= hi:
        raise ValueError(f"{label} must be from {lo} to {hi}")
    return type(default)(v)


def check_options(values: dict | None) -> dict:
    """All the options, defaults for those not given; ValueError for an unknown option or a bad value."""
    out = {k: s[0] for k, s in OPTIONS.items()}
    for k, v in (values or {}).items():
        out[k] = check_value(OPTIONS, k, v)
    for lo, hi in (("min_area", "max_area"), ("min_chars", "max_chars"), ("min_blocks", "max_blocks")):
        if out[lo] > out[hi]:
            raise ValueError(f"{OPTIONS[lo][3]} is more than {OPTIONS[hi][3].lower()}")
    return out


def check_names(names) -> list[str]:
    """The datasets' names as their folders have them, each once, sorted: one set of datasets, one key."""
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise ValueError("Choose the datasets to bake")
    if len(names) > 255:
        raise ValueError("A bake takes up to 255 datasets")
    return sorted({datasets.load_meta(n)["name"] for n in names}, key=str.casefold)


# ---------------------------------------------------------------- cache key

_digests: dict[Path, tuple[tuple[int, int], str]] = {}  # file → ((size, mtime), sha256)


def _digest(path: Path) -> str:
    """The file's sha256, "" if there's no such file. Remembered while its size and time stay the same."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return ""
    stamp = (st.st_size, st.st_mtime_ns)
    memo = _digests.get(path)
    if memo and memo[0] == stamp:
        return memo[1]
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    _digests[path] = (stamp, h.hexdigest())
    return h.hexdigest()


def sources(names: list[str]) -> dict:
    """{dataset: hash of its source files}"""
    return {n: hashlib.sha256(" ".join(_digest(datasets.folder(n) / f)
                                       for f in (annotations.FILE, datasets.POSTS)).encode()).hexdigest()[:16]
            for n in names}


def cache_key(names: list[str], options: dict, cfg: dict) -> str:
    """The key of a bake of these datasets (check_names()) with these options (check_options()) and
    validation settings, as the files are now."""
    used = {k: v for k, v in options.items() if k not in ADDED_LATER or v != ADDED_LATER[k]}
    parts = {"format": FORMAT, "sources": sources(names), "options": used, "settings": cfg}
    if options.get("skip_watermarks"):
        parts["watermark"] = watermark.VERSION
    blob = json.dumps(parts, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def path_of(key: str) -> Path:
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        raise ValueError(f"Bad bake key {key!r}")
    return DIR / f"{key}{EXT}"


# ---------------------------------------------------------------- baking

_baking = threading.Lock()


def bake(names, options: dict | None = None, status=None) -> dict:
    """Bake the usable posts of these datasets with these options, or find the bake made from the same
    input → info() of the file, with "cached": whether it was there already. status(text) hears how it goes.
    ValueError for bad input, or when no post passes."""
    names, options, cfg = check_names(names), check_options(options), settings.load()
    with _baking:
        if status:
            status("Checking the datasets…")
        key = cache_key(names, options, cfg)
        path = path_of(key)
        if path.is_file():
            try:
                return {**info(path), "cached": True}
            except ValueError:
                pass  # a broken file: baked again
        posts, metas, skipped, usable = [], [], dict.fromkeys(("watermarks", "area", "blocks", "chars", "duplicates", "unfit"), 0), 0
        for n, name in enumerate(names):
            if status:
                status(f"Reading {name} ({n + 1}/{len(names)})…")
            ds, entries = datasets.load(name), annotations.load(name)
            metas.append({"name": name, "owner_id": ds.meta.get("owner_id"),
                          "group": (ds.meta.get("group") or {}).get("name"), "usable": 0, "baked": 0})
            for p in ds.posts:
                e = entries.get(annotations.key(p))
                c = annotations.check(e, cfg) if e else None
                if not c or c["problem"]:
                    continue
                usable += 1
                metas[n]["usable"] += 1
                why, post = _post(n, p, e, c["texts"], options)
                if why:
                    skipped[why] += 1
                else:
                    posts.append(post)
        if options["skip_duplicates"]:
            n = len(posts)
            posts = _dedupe(posts)
            skipped["duplicates"] = n - len(posts)
        if not posts:
            raise ValueError(f"No post to bake: {usable} usable, all left out by the options")
        for p in posts:
            metas[p["dataset"]]["baked"] += 1
        if status:
            status(f"Writing {len(posts)} posts…")
        meta = {"format": FORMAT, "created_at": int(time.time()), "datasets": metas, "options": options,
                "settings": cfg, "sources": sources(names), "usable": usable, "skipped": skipped}
        _write(path, posts, meta, DEBUG if options["debug"] else 0)
        return {**info(path), "cached": False}


def _post(ds: int, p: dict, e: dict, texts: list[int], options: dict) -> tuple[str | None, dict | None]:
    """(None, the post's record and what the index needs), or (why it's left out, None)."""
    if options["skip_watermarks"]:
        texts = [i for i in texts if not (watermark.is_watermark(e["blocks"][i], e) or watermark.is_noise(e["blocks"][i]))]
        if not texts:
            return "watermarks", None
    texts = [i for i in texts if options["min_area"] <= _area(e["blocks"][i], e) <= options["max_area"]]
    if not texts:
        return "area", None
    if not options["min_blocks"] <= len(texts) <= options["max_blocks"]:
        return "blocks", None
    blocks = [e["blocks"][i] for i in texts]
    if not all(options["min_chars"] <= len(_SPACE.sub("", b["text"])) <= options["max_chars"] for b in blocks):
        return "chars", None
    url = (annotations.image_url(e, p) or "").encode("utf-8")
    if not url:
        return "unfit", None
    try:
        rec = bytearray(RECORD.pack(p["owner_id"], p["id"], ds, e["w"], e["h"], len(url)))
        rec += url
        rec.append(len(blocks))
        for b in blocks:
            rec += BLOCK.pack(*b["box"], len(b["lines"]))
            for i in b["lines"]:
                rec += LINE.pack(*e["lines"][i]["box"])
        if options["debug"]:
            extra = {"date": p.get("date"), "likes": p.get("likes"), "texts": [b["text"] for b in blocks],
                     "src": texts, **({"image": e["image"]} if e.get("image") else {})}
            data = json.dumps(extra, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            rec += U32.pack(len(data)) + data
    except struct.error:  # a size or box beyond 65535, too many lines, a negative coordinate
        return "unfit", None
    return None, {"dataset": ds, "record": bytes(rec), "likes": p.get("likes") or 0,
                  "sizes": [(b["box"][2] - b["box"][0], b["box"][3] - b["box"][1]) for b in blocks],
                  "text": same_text([b["text"] for b in blocks])}


def same_text(texts: list[str]) -> str | None:
    """The same for posts whose blocks have the same texts: duplicates. None if there's too little text to tell."""
    text = "|".join(_NOT_ALNUM.sub("", t).casefold() for t in texts)
    return text if len(text) - text.count("|") >= DUP_MIN else None


def _area(block: dict, e: dict) -> float:
    """How much of the image the block covers, %."""
    x0, y0, x1, y1 = block["box"]
    return (x1 - x0) * (y1 - y0) / (e["w"] * e["h"]) * 100


def _dedupe(posts: list[dict]) -> list[dict]:
    """Of the posts with the same text, the most liked one (the first of those, on a tie); the order stays."""
    best: dict[str, int] = {}
    for i, p in enumerate(posts):
        if p["text"] is not None and (p["text"] not in best or p["likes"] > posts[best[p["text"]]]["likes"]):
            best[p["text"]] = i
    keep = set(best.values())
    return [p for i, p in enumerate(posts) if p["text"] is None or i in keep]


def _write(path: Path, posts: list[dict], meta: dict, flags: int) -> None:
    sizes = np.array([s for p in posts for s in p["sizes"]], "<u2").reshape(-1, 2)
    offsets = np.cumsum([0] + [len(p["record"]) for p in posts], dtype=np.int64)
    first = np.cumsum([0] + [len(p["sizes"]) for p in posts], dtype=np.int64)
    meta = {**meta, "posts": len(posts), "blocks": len(sizes)}
    head = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    index_at = -(-(HEADER.size + len(head)) // 4) * 4
    data_at = index_at + 4 * 2 * (len(posts) + 1) + sizes.nbytes
    DIR.mkdir(exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "wb") as f:  # a crash never leaves a half-written bake behind
        f.write(HEADER.pack(MAGIC, FORMAT, flags, len(posts), len(sizes), len(head), index_at, data_at))
        f.write(head + b"\0" * (index_at - HEADER.size - len(head)))
        f.write(offsets.astype("<u4").tobytes() + first.astype("<u4").tobytes() + sizes.tobytes())
        for p in posts:
            f.write(p["record"])
    os.replace(tmp, path)


# ---------------------------------------------------------------- reading

def _read_head(f) -> tuple[tuple, dict]:
    """(header fields, meta) of an open bake; ValueError if it isn't one."""
    raw = f.read(HEADER.size)
    if len(raw) < HEADER.size or raw[:8] != MAGIC:
        raise ValueError("Not a bake file")
    head = HEADER.unpack(raw)
    if head[1] != FORMAT:
        raise ValueError(f"Bake format {head[1]}, this code reads {FORMAT}")
    try:
        return head, json.loads(f.read(head[5]))
    except ValueError:
        raise ValueError("Broken bake file: bad meta") from None


def info(path: Path) -> dict:
    """What a bake is, from its header (the posts aren't read): its meta and
    {"key", "file", "path", "size", "posts", "blocks", "debug"}."""
    path = Path(path)
    with open(path, "rb") as f:
        head, meta = _read_head(f)
    meta["options"] = {**ADDED_LATER, **meta["options"]}
    return {**meta, "key": path.stem, "file": path.name, "path": str(path), "size": path.stat().st_size,
            "posts": head[3], "blocks": head[4], "debug": bool(head[2] & DEBUG)}


class Bake:
    """A bake file: its meta and index in memory, the posts' records read from the file when needed.
    The file isn't kept open."""

    def __init__(self, path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            (_, _, flags, n, m, _, index_at, data_at), self.meta = _read_head(f)
            f.seek(index_at)
            index = f.read(data_at - index_at)
            data_len = f.seek(0, os.SEEK_END) - data_at
        if len(index) != 8 * (n + 1) + 4 * m:
            raise ValueError("Broken bake file: bad index")
        self.debug = bool(flags & DEBUG)
        self.data_at = data_at
        self.offsets = np.frombuffer(index, "<u4", n + 1).astype(np.int64)
        self.first_block = np.frombuffer(index, "<u4", n + 1, 4 * (n + 1)).astype(np.int64)
        self.sizes = np.frombuffer(index, "<u2", 2 * m, 8 * (n + 1)).reshape(m, 2)
        if (n and (np.diff(self.offsets) <= 0).any()) or self.offsets[-1] != data_len \
                or (np.diff(self.first_block) <= 0).any() or self.first_block[-1] != m:
            raise ValueError("Broken bake file: bad index")
        self._numbers: dict[tuple[int, int], int] | None = None  # see find()
        self._shape = np.log(np.maximum(self.sizes[:, 0], 1) / np.maximum(self.sizes[:, 1], 1))

    def __len__(self) -> int:
        return len(self.offsets) - 1

    @property
    def key(self) -> str:
        return self.path.stem

    def block_count(self, i: int) -> int:
        return int(self.first_block[i + 1] - self.first_block[i])

    def find(self, owner_id: int, post_id: int) -> int | None:
        """The number of this post in the bake, None if it isn't there. The first call reads all posts."""
        if self._numbers is None:
            with open(self.path, "rb") as f:
                f.seek(self.data_at)
                data = f.read()
            self._numbers = {RECORD.unpack_from(data, at)[:2]: i for i, at in enumerate(self.offsets[:-1])}
        return self._numbers.get((owner_id, post_id))

    def entry(self, i: int) -> dict:
        """Post i, an entry as compose.make_meme takes it:
        {"owner_id", "id", "key", "dataset", "url", "w", "h", "lines": [{"box"}], "blocks": [{"box", "lines"}]}
        With debug data also "date", "likes", "image", and in each block "text" and "src" (its id in the annotations)."""
        if not 0 <= i < len(self):
            raise IndexError(f"No post {i} in the bake: it has {len(self)}")
        with open(self.path, "rb") as f:
            f.seek(self.data_at + int(self.offsets[i]))
            return self._parse(f.read(int(self.offsets[i + 1] - self.offsets[i])))

    def entries(self) -> list[dict]:
        """All posts, read in one go."""
        with open(self.path, "rb") as f:
            f.seek(self.data_at)
            data = f.read()
        return [self._parse(data[a:b]) for a, b in zip(self.offsets[:-1], self.offsets[1:])]

    def _parse(self, rec: bytes) -> dict:
        owner_id, post_id, ds, w, h, n = RECORD.unpack_from(rec)
        at = RECORD.size + n
        e = {"owner_id": owner_id, "id": post_id, "key": f"{owner_id}_{post_id}",
             "dataset": self.meta["datasets"][ds]["name"], "url": rec[RECORD.size:at].decode("utf-8"),
             "w": w, "h": h, "lines": [], "blocks": []}
        at += 1
        for _ in range(rec[at - 1]):
            *box, n = BLOCK.unpack_from(rec, at)
            at += BLOCK.size
            e["blocks"].append({"box": box, "lines": list(range(len(e["lines"]), len(e["lines"]) + n))})
            for _ in range(n):
                e["lines"].append({"box": list(LINE.unpack_from(rec, at))})
                at += LINE.size
        if self.debug:
            (n,) = U32.unpack_from(rec, at)
            extra = json.loads(rec[at + 4:at + 4 + n])
            for b, text, src in zip(e["blocks"], extra.pop("texts"), extra.pop("src")):
                b["text"], b["src"] = text, src
            e.update(extra)
        return e

    # ------------------------------------------------------------ picking by dice (only the index is needed)

    def random_meme(self, rng: random.Random | None = None,
                    donors_from: Bake | None = None, not_base=(), not_donors=()) -> tuple[int, list[tuple[int, int]]]:
        """A random base post and, for each of its blocks, a donor (post, block): of another post (each
        donor a different one, while there are enough), its block of a shape similar to the base block's.
        donors_from: the bake to take the donors from, if not this one; not_base: posts not to take as the
        base, they may still be donors; not_donors: posts not to take as donors, numbered as in the donors' bake.
        Both e.g. of blacklist.numbers(). ValueError if that leaves none."""
        rng = rng or random
        if not len(self):
            raise ValueError("The bake has no posts")
        bases = sorted(set(range(len(self))) - set(not_base))
        if not bases:
            raise ValueError("Every post of the bake is blacklisted as a base")
        base = rng.choice(bases)
        donors, taken = [], set()
        for b in range(self.first_block[base], self.first_block[base + 1]):
            donors.append(self.random_donor(base, int(b - self.first_block[base]), taken, rng, donors_from, not_donors))
            taken.add(donors[-1][0])
        return base, donors

    def random_donor(self, base: int, block: int, taken=(), rng: random.Random | None = None,
                     donors_from: Bake | None = None, not_donors=()) -> tuple[int, int]:
        """A donor (post, block) for that block of the base post, not one of the taken posts: among the blocks
        of the most similar shape, as a block is pasted scaled to fit and one of another shape leaves much of
        the base block bare. A tiny bake may give a taken post, or the base itself. donors_from: the bake to
        take it from, if not this one; the donor and the taken posts are numbered as there. not_donors: posts
        never to give, however tiny the bake; ValueError if there are no others."""
        rng, pool = rng or random, self if donors_from is None else donors_from
        if not 0 <= base < len(self) or not 0 <= block < self.block_count(base):
            raise IndexError(f"No block {block} of post {base} in the bake")
        if pool is self:
            itself = {base}
        else:
            e = self.entry(base)
            itself = {pool.find(e["owner_id"], e["id"])} - {None}
        misfit = np.abs(pool._shape - self._shape[self.first_block[base] + block])
        for leave_out in (itself | set(taken), itself, set()):
            m = misfit.copy()
            for p in leave_out | set(not_donors):
                m[pool.first_block[p]:pool.first_block[p + 1]] = np.inf
            n = int(np.isfinite(m).sum())
            if n:
                break
        else:
            raise ValueError("Every post of the bake is blacklisted as a donor")
        k = min(n, max(FIT_MIN, math.ceil(n * FIT_SHARE)))
        b = int(rng.choice(np.argpartition(m, k - 1)[:k]))
        post = int(np.searchsorted(pool.first_block, b, "right") - 1)
        return post, b - int(pool.first_block[post])


# ---------------------------------------------------------------- the bakes kept

_open: dict[str, tuple[int, Bake]] = {}  # key → (file time, the bake)


def load(key: str) -> Bake:
    """The bake with this key (FileNotFoundError if there's none); its index is read once."""
    path = path_of(key)
    try:
        mtime = path.stat().st_mtime_ns
    except FileNotFoundError:
        raise FileNotFoundError(f"There is no bake {key}") from None
    if key not in _open or _open[key][0] != mtime:
        _open[key] = (mtime, Bake(path))
    return _open[key][1]


def list_all() -> list[dict]:
    """info() of every bake kept, newest first, with "outdated": its datasets, their files or the
    validation settings have changed since (baking it again makes another file). A file that can't be
    read is listed as {"key", "file", "size", "error"}."""
    out, cfg = [], settings.load()
    for path in DIR.glob(f"*{EXT}") if DIR.is_dir() else ():
        if not KEY_RE.fullmatch(path.stem):
            continue
        try:
            i = info(path)
        except (OSError, ValueError) as e:
            out.append({"key": path.stem, "file": path.name, "size": path.stat().st_size, "error": str(e)})
            continue
        try:
            names = check_names([d["name"] for d in i["datasets"]])
            i["outdated"] = len(names) != len(i["datasets"]) or cache_key(names, i["options"], cfg) != i["key"]
        except (OSError, ValueError, KeyError, TypeError):
            i["outdated"] = True  # a dataset was deleted
        out.append(i)
    return sorted(out, key=lambda i: i.get("created_at", 0), reverse=True)


def delete(key: str) -> bool:
    """Delete a bake; False if there was none."""
    path = path_of(key)
    _open.pop(key, None)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
