"""Making random memes, and posting them to the community's wall: postponed, one every so often, or right away.

make() makes them (memes.py) from two bakes of the chosen datasets: base posts are of one, text donors of the other,
each with its own options (the same options: the same bake). Posts blacklisted as a base or as a donor (blacklist.py)
aren't used as one. A meme that can't be made (an image is gone from VK) is replaced with another.

post() uploads and posts (vk_post.py) one meme made earlier, by its file in output/: just now, or in another run of the
program, see saved(). The page has a queue of them and calls it for each, so memes can be made while others are being posted.

After every postponed post the time for the one after it is saved to data/poster.json {"next_start"}, so the
next one goes on from there.

With "fill", postponed posts first go to the gaps in the community's schedule, where a post was deleted: between
neighbor posts about two periods apart or more (gaps_in()). Those don't change when the next one is due.

What was posted is added to output/posts.jsonl, a line for each post:
    {"created_at", "url", "publish_at": unix time, or null if it was posted right away, "file", "base", "donors"}
The url of a postponed post works until it's published: then VK gives the post another number.
"""
from __future__ import annotations

import http.client
import json
import math
import time
import urllib.parse
from dataclasses import dataclass

import cv2

import bake
import blacklist
import compose
import datasets
import imgutil
import memes
import vk_post

LOG = "posts.jsonl"
MAX_POSTS = 500   # to make in one go
TRIES = 5         # memes to try for one post
LEAD = 120        # a postponed post is at least this many seconds ahead, so it's really postponed
MIN_PERIOD = 60   # seconds between postponed posts
GAP_SLACK = 0.1   # a gap may be this share of a period too short for its posts: those are put a bit closer

last_post = 0  # unix time of the last post made since the start of the program


@dataclass
class Plan:
    start: int | None = None  # unix time of the post; None or a time that has passed: now
    period: int = 3600        # seconds from it to the next one
    now: bool = False         # post right away: no start, no period
    fill: bool = False        # a postponed post goes to the first gap in the schedule, if there is one
    info: bool = False        # the post's text: links to the posts the meme is made of


def check_plan(d: dict) -> Plan:
    """A Plan from the page's {"start", "period" (seconds), "now", "fill", "info"}; ValueError if it's bad."""
    if not isinstance(d, dict):
        raise ValueError("Bad plan")
    p = Plan(**{k: d[k] for k in Plan.__dataclass_fields__ if k in d})
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if not all(isinstance(v, bool) for v in (p.now, p.fill, p.info)):
        raise ValueError("now, fill and info must be on or off")
    if not p.now:
        if not number(p.period) or p.period < MIN_PERIOD:
            raise ValueError("The period must be at least a minute")
        if p.start is not None and not number(p.start):
            raise ValueError("The start must be a time")
        p.period, p.start = int(p.period), None if p.start is None else int(p.start)
    return p


# ---------------------------------------------------------------- making

def make(names, base: dict | None, donors: dict | None, margin: dict | None = None, count: int = 1,
         status=lambda text: None, done=lambda **meme: None) -> int:
    """Make memes from these datasets, with these bake options for base posts and for text donors and this margin
    around the donors' text (compose.MARGIN) → how many. status(text) hears how it goes; done(...) is called after each
    with {"n", "file" (in output/), "image" (its address in the app), "sources": links to the original posts}.
    ValueError for bad input."""
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_POSTS:
        raise ValueError(f"Number of posts must be a whole number from 1 to {MAX_POSTS}")
    margin, names = compose.check_margin(margin), bake.check_names(names)
    b, pool = _bake("Base", names, base, status), _bake("Text donors", names, donors, status)
    used = set()
    for n in range(1, count + 1):
        status(f"Making meme {n} of {count}…")
        meme = _make(b, pool, used, margin)
        done(n=n, file=meme["file"], image=f"/output/{urllib.parse.quote(meme['file'])}", sources=_sources(meme["recipe"]))
    return count


def _bake(what: str, names: list[str], options: dict | None, status) -> bake.Bake:
    """The bake with these options; what it's for is told in the status and in what's wrong with them."""
    try:
        return bake.load(bake.bake(names, options, status=lambda text: status(f"{what}: {text}"))["key"])
    except ValueError as e:
        raise ValueError(f"{what}: {e}") from None


def _make(b: bake.Bake, pool: bake.Bake, used: set[int], margin: dict) -> dict:
    """A random meme on a base post that isn't banned, nor used in this run yet (while there are such), with text
    donors of the pool that aren't banned."""
    for attempt in range(TRIES):
        # each time anew: posts may be banned while memes are being made
        not_base, not_donors = blacklist.numbers(b, "base"), blacklist.numbers(pool, "donor")
        skip = not_base | used
        base, donors = b.random_meme(donors_from=pool, not_base=skip if len(skip) < len(b) else not_base, not_donors=not_donors)
        used.add(base)
        try:
            return memes.create(b, base, list(range(len(donors))), donors, margin, pool)
        except (OSError, ValueError, http.client.HTTPException, cv2.error) as e:
            print(f"Couldn't make a meme, trying another: {type(e).__name__}: {e}")
            error = e
    raise ValueError(f"Couldn't make a meme {TRIES} times in a row, the last time: {type(error).__name__}: {error}")


def _sources(recipe: dict) -> list[str]:
    """Links to the posts a meme is made of, the base first."""
    return [f"https://vk.com/wall{k}" for k in dict.fromkeys(_keys(recipe))]  # a tiny bake may give one post twice


def _keys(recipe: dict) -> list[str]:
    return [p["key"] for p in [recipe["base"]] + recipe["donors"]]


# ---------------------------------------------------------------- the memes made before

# Which of them to list: name → whether a meme is one, by its last post, see _posted(), and the time now
ONLY = {
    "all": lambda post, now: True,
    "unposted": lambda post, now: post is None,
    "posted": lambda post, now: post is not None,  # the postponed ones too
    "published": lambda post, now: post is not None and (post["publish_at"] or 0) <= now,
}


def saved(count: int, before: str | None = None, only: str = "all") -> dict:
    """The memes in output/, the newest first, whoever made them: up to count of them, those older than the file before
    → {"memes": [{"file", "sources", "posted": {"created_at", "publish_at"} of its last post, or None}], "total": how many
    there are}. only: which of them, see ONLY; ValueError if it's none of those."""
    if only not in ONLY:
        raise ValueError(f"The memes to show are one of: {', '.join(ONLY)}")
    posted, now = _posted(), time.time()
    files = [f for f in memes.saved() if ONLY[only](posted.get(f), now)]
    page = [f for f in files if before is None or f < before][:max(0, count)]
    return {"memes": [{"file": f, "sources": _sources_of(f), "posted": posted.get(f)} for f in page], "total": len(files)}


def _posted() -> dict[str, dict]:
    """file → when it was posted and when that's published, from the log."""
    try:
        lines = (memes.OUTPUT / LOG).read_text("utf-8").splitlines()
    except FileNotFoundError:
        return {}
    out = {}
    for line in lines:
        try:
            p = json.loads(line)
            out[p["file"]] = {"created_at": p["created_at"], "publish_at": p["publish_at"]}
        except (ValueError, KeyError, TypeError):
            pass  # a broken line isn't a reason to show nothing
    return out


def _sources_of(file: str) -> list[str]:
    try:
        return _sources(json.loads((memes.OUTPUT / file).with_suffix(".json").read_text("utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return []


# ---------------------------------------------------------------- posting

def post(file, plan: Plan) -> dict:
    """Post a meme made earlier, a file in output/ → {"url": the post, "publish_at": None if it isn't postponed,
    "gap": whether it filled a gap, "next_start": see next_start()}. VKError when VK refuses or a key is missing,
    ValueError if there's no such meme."""
    path = memes.served_image(f"/output/{file}")
    if not path or not path.is_file() or not path.with_suffix(".json").is_file():
        raise ValueError(f"There is no meme {file} in output/")
    recipe = json.loads(path.with_suffix(".json").read_text("utf-8"))
    group, user = vk_post.group_client(), vk_post.user_client()
    found = gaps(plan.period) if plan.fill and not plan.now else []
    photo, at = vk_post.upload_photo(path.read_bytes(), user), None
    soonest = int(time.time()) + LEAD
    gap = next((t for t in found if t >= soonest), None)
    if gap:
        at = gap
    elif not plan.now:
        at = -(-max(plan.start or 0, soonest) // 60) * 60  # whole minutes, as the page shows them
    url = vk_post.post(photo, "\n".join(_sources(recipe)) if plan.info else "", at, group)
    global last_post
    last_post = int(time.time())
    if at and not gap:
        imgutil.write_bytes(_state_file(), json.dumps({"next_start": at + plan.period}).encode())
    base, *donors = _keys(recipe)
    with open(memes.OUTPUT / LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"created_at": last_post, "url": url, "publish_at": at, "file": file,
                            "base": base, "donors": donors}, ensure_ascii=False) + "\n")
    print(f"Posted {url}" + (time.strftime(", to be published %Y-%m-%d %H:%M", time.localtime(at)) if at else ""))
    return {"url": url, "publish_at": at, "gap": bool(gap), "next_start": next_start()}


def _state_file():
    return datasets.DATA_DIR / "poster.json"


def next_start() -> int | None:
    """When the next post is due: one period after the last one postponed here. None if that has passed."""
    try:
        at = json.loads(_state_file().read_text("utf-8"))["next_start"]
    except (FileNotFoundError, ValueError, KeyError):
        return None
    return at if at > time.time() else None


def last_postponed() -> int | None:
    """When the last of the community's postponed posts is published, made here or not; None if there are none.
    VKError if VK can't be asked: it takes the user key, as a community key can't read posts."""
    return max(_postponed(vk_post.user_client()), default=None)


def _postponed(vk) -> list[int]:
    """When each of the community's postponed posts is published."""
    dates, offset, total = [], 0, 1
    while offset < total:
        r = vk.call("wall.get", owner_id=-vk_post.GROUP_ID, filter="postponed", count=100, offset=offset)
        dates += [p["date"] for p in r["items"]]
        offset, total = offset + 100, r["count"]
    return dates


def gaps(period: int) -> list[int]:
    """The times of the posts missing from the community's schedule now, see gaps_in(). The last post already
    published is part of the schedule: the next one may be what's missing. VKError if VK can't be asked."""
    vk = vk_post.user_client()
    dates = _postponed(vk)
    if not dates:
        return []
    last = vk.call("wall.get", owner_id=-vk_post.GROUP_ID, count=2)["items"]  # two: a pinned post comes first
    return gaps_in(dates + [max(p["date"] for p in last)] if last else dates, period, int(time.time()) + LEAD)


def gaps_in(dates: list[int], period: int, soonest: int) -> list[int]:
    """Times for the posts missing between neighbors of these, one period apart; none before soonest.
    Neighbors are to be at least two periods apart, or a bit less (GAP_SLACK): then what's between them is
    split evenly. In whole minutes."""
    out, dates = [], sorted(set(dates))
    for a, b in zip(dates, dates[1:]):
        parts = math.floor((b - a) / period + GAP_SLACK)
        step = min(period, (b - a) / max(1, parts))
        out += [round((a + k * step) / 60) * 60 for k in range(1, parts)]
    return [t for t in out if t >= soonest]
