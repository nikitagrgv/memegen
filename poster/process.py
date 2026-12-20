"""Making random memes and posting them to the community's wall, postponed, one every so often, or right away.

Each is made from the bake of the chosen datasets and options (memes.py), uploaded and posted (vk_post.py)
before the next one, so a run that fails or is stopped leaves complete posts. A meme that can't be made (an
image is gone from VK) is replaced with another. Anything VK refuses ends the run: the next one would be too.
Memes made earlier (a "dry" run only makes them) can be posted later by their files in output/.

After every postponed post the time for the one after it is saved to data/poster.json {"next_start"}, so the
next run goes on from there.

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
import datasets
import imgutil
import memes
import vk_post

LOG = "posts.jsonl"
MAX_POSTS = 500
TRIES = 5         # memes to try for one post
LEAD = 120        # a postponed post is at least this many seconds ahead, so it's really postponed
MIN_PERIOD = 60   # seconds between postponed posts
MAX_DELAY = 3600

_last_post = -math.inf  # time.monotonic() of the last post made, in any run


@dataclass
class Plan:
    count: int = 10           # how many memes to make (not used for memes made earlier)
    start: int | None = None  # unix time of the first post; None or a time that has passed: now
    period: int = 3600        # seconds from post to post
    now: bool = False         # post right away: no start, no period
    info: bool = False        # the post's text: links to the posts the meme is made of
    dry: bool = False         # only make the memes
    delay: float = 0          # at least this many seconds between making posts, so VK doesn't take it for spam


def check_plan(d: dict) -> Plan:
    """A Plan from the page's {"count", "start", "period" (seconds), "now", "info", "dry", "delay"}; ValueError if it's bad."""
    p = Plan(**{k: d[k] for k in Plan.__dataclass_fields__ if k in d})
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if not number(p.count) or p.count != int(p.count) or not 1 <= p.count <= MAX_POSTS:
        raise ValueError(f"Number of posts must be a whole number from 1 to {MAX_POSTS}")
    if not all(isinstance(v, bool) for v in (p.now, p.info, p.dry)):
        raise ValueError("now, info and dry must be on or off")
    if not number(p.delay) or not 0 <= p.delay <= MAX_DELAY:
        raise ValueError(f"The delay must be from 0 to {MAX_DELAY} seconds")
    if not p.now:
        if not number(p.period) or p.period < MIN_PERIOD:
            raise ValueError("The period must be at least a minute")
        if p.start is not None and not number(p.start):
            raise ValueError("The start must be a time")
    p.count, p.period, p.start = int(p.count), int(p.period), None if p.start is None else int(p.start)
    return p


def run(names, options: dict | None, plan: Plan, status=lambda text: None, done=lambda **post: None) -> int:
    """Make plan.count memes from these datasets with these bake options, and post them unless it's a dry run
    → how many. status(text) hears how it goes; done(...) is called after each with
        {"n", "file" (in output/), "image" (its address in the app), "sources": links to the original posts,
         "url": the post, None in a dry run, "publish_at": None if it isn't postponed, "next_start": see next_start()}
    VKError when VK refuses, ValueError for bad input."""
    poster = None if plan.dry else _Poster(plan)
    b = bake.load(bake.bake(names, options, status=status)["key"])
    used = set()
    for n in range(1, plan.count + 1):
        status(f"Making meme {n} of {plan.count}…")
        meme = _make(b, used)
        _finish(n, plan.count, meme["file"], meme["recipe"], poster, status, done)
    return plan.count


def post_made(files, plan: Plan, status=lambda text: None, done=lambda **post: None) -> int:
    """Post memes made earlier: files in output/, in this order. As run() otherwise."""
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_POSTS or not all(isinstance(f, str) for f in files):
        raise ValueError("No memes to post")
    found = []
    for f in files:  # all checked before the first one is posted
        path = memes.served_image(f"/output/{f}")
        try:
            found.append((f, json.loads(path.with_suffix(".json").read_text("utf-8")) if path and path.is_file() else None))
        except FileNotFoundError:
            found.append((f, None))
        if not found[-1][1]:
            raise ValueError(f"There is no meme {f} in output/")
    poster = _Poster(plan)
    for n, (f, recipe) in enumerate(found, 1):
        _finish(n, len(found), f, recipe, poster, status, done)
    return len(found)


def _finish(n: int, count: int, file: str, recipe: dict, poster: _Poster | None, status, done) -> None:
    keys = [p["key"] for p in [recipe["base"]] + recipe["donors"]]
    sources = [f"https://vk.com/wall{k}" for k in dict.fromkeys(keys)]  # a tiny bake may give one post twice
    url = at = None
    if poster:
        poster.wait(status)
        status(f"Posting {n} of {count}…")
        url, at = poster.post(file, sources, keys)
    done(n=n, file=file, image=f"/output/{urllib.parse.quote(file)}", sources=sources, url=url, publish_at=at,
         next_start=next_start())


class _Poster:
    """Posts memes one after another by the plan. VKError if a key is missing."""

    def __init__(self, plan: Plan):
        self.plan, self.group, self.user = plan, vk_post.group_client(), vk_post.user_client()
        self.next = max(plan.start or 0, int(time.time()))

    def wait(self, status) -> None:
        """Let the plan's delay pass since the last post. Says so every second: that's also when a closed page is noticed."""
        while (left := _last_post + self.plan.delay - time.monotonic()) > 0:
            status(f"Waiting {math.ceil(left)} s before the next post…")
            time.sleep(min(1, left))

    def post(self, file: str, sources: list[str], keys: list[str]) -> tuple[str, int | None]:
        photo, at = vk_post.upload_photo((memes.OUTPUT / file).read_bytes(), self.user), None
        if not self.plan.now:
            at = -(-max(self.next, int(time.time()) + LEAD) // 60) * 60  # whole minutes, as the page shows them
        url = vk_post.post(photo, "\n".join(sources) if self.plan.info else "", at, self.group)
        global _last_post
        _last_post = time.monotonic()
        with open(memes.OUTPUT / LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"created_at": int(time.time()), "url": url, "publish_at": at, "file": file,
                                "base": keys[0], "donors": keys[1:]}, ensure_ascii=False) + "\n")
        if at:
            self.next = at + self.plan.period
            imgutil.write_bytes(_state_file(), json.dumps({"next_start": self.next}).encode())
        print(f"Posted {url}" + (time.strftime(", to be published %Y-%m-%d %H:%M", time.localtime(at)) if at else ""))
        return url, at


def _make(b: bake.Bake, used: set[int]) -> dict:
    """A random meme on a base post not used in this run yet (while there are such)."""
    for attempt in range(TRIES):
        base, donors = b.random_meme()
        while base in used and len(used) < len(b):
            base, donors = b.random_meme()
        used.add(base)
        try:
            return memes.create(b, base, list(range(len(donors))), donors)
        except (OSError, ValueError, http.client.HTTPException, cv2.error) as e:
            print(f"Couldn't make a meme, trying another: {type(e).__name__}: {e}")
            error = e
    raise ValueError(f"Couldn't make a meme {TRIES} times in a row, the last time: {type(error).__name__}: {error}")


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
    vk, dates, offset, total = vk_post.user_client(), [], 0, 1
    while offset < total:
        r = vk.call("wall.get", owner_id=-vk_post.GROUP_ID, filter="postponed", count=100, offset=offset)
        dates += [p["date"] for p in r["items"]]
        offset, total = offset + 100, r["count"]
    return max(dates, default=None)
