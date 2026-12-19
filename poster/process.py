"""Making a series of random memes and posting them to the community's wall: postponed, one every so often,
or all right away.

Each is made from the bake of the chosen datasets and options (memes.py), uploaded and posted (vk_post.py)
before the next one, so a run that fails or is stopped leaves complete posts. A meme that can't be made (an
image is gone from VK) is replaced with another. Anything VK refuses ends the run: the next one would be too.

What was posted is added to output/posts.jsonl, a line for each post:
    {"created_at", "url", "publish_at": unix time, or null if it was posted right away, "file", "base", "donors"}
The url of a postponed post works until it's published: then VK gives the post another number.
"""
from __future__ import annotations

import http.client
import json
import math
import time
from dataclasses import dataclass

import cv2

import bake
import memes
import vk_post

LOG = "posts.jsonl"
MAX_POSTS = 500
TRIES = 5         # memes to try for one post
LEAD = 120        # a postponed post is at least this many seconds ahead, so it's really postponed
MIN_PERIOD = 60   # seconds between postponed posts


@dataclass
class Plan:
    count: int = 10
    start: int | None = None  # unix time of the first post; None: now
    period: int = 3600        # seconds from post to post
    now: bool = False         # post right away: no start, no period
    info: bool = False        # the post's text: links to the posts the meme is made of
    dry: bool = False         # only make the memes


def check_plan(d: dict) -> Plan:
    """A Plan from the page's {"count", "start", "period" (seconds), "now", "info", "dry"}; ValueError if it's bad."""
    p = Plan(**{k: d[k] for k in Plan.__dataclass_fields__ if k in d})
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if not number(p.count) or p.count != int(p.count) or not 1 <= p.count <= MAX_POSTS:
        raise ValueError(f"Number of posts must be a whole number from 1 to {MAX_POSTS}")
    if not all(isinstance(v, bool) for v in (p.now, p.info, p.dry)):
        raise ValueError("now, info and dry must be on or off")
    if not p.now:
        if not number(p.period) or p.period < MIN_PERIOD:
            raise ValueError("The period must be at least a minute")
        if p.start is not None and (not number(p.start) or p.start < time.time() - 60):
            raise ValueError("The start is in the past")
    p.count, p.period, p.start = int(p.count), int(p.period), None if p.start is None else int(p.start)
    return p


def run(names, options: dict | None, plan: Plan, status=lambda text: None, done=lambda **post: None) -> int:
    """→ how many posts were made. status(text) hears how it goes; done(n, url, publish_at, image, sources)
    is called after each post (url is None in a dry run). VKError when VK refuses, ValueError for bad input."""
    group, user = (None, None) if plan.dry else (vk_post.group_client(), vk_post.user_client())
    b = bake.load(bake.bake(names, options, status=status)["key"])
    start, last, used = plan.start or int(time.time()), 0, set()
    for n in range(plan.count):
        status(f"Making meme {n + 1} of {plan.count}…")
        meme = _make(b, used)
        sources = [f"https://vk.com/wall{p['key']}" for p in [meme["recipe"]["base"]] + meme["recipe"]["donors"]]
        sources = list(dict.fromkeys(sources))  # a tiny bake may give one post twice
        url, at = None, None
        if not plan.dry:
            status(f"Uploading {n + 1} of {plan.count}…")
            photo = vk_post.upload_photo((memes.OUTPUT / meme["file"]).read_bytes(), user)
        if not plan.now:
            at = last = max(start + n * plan.period, int(time.time()) + LEAD, last + MIN_PERIOD)
        if not plan.dry:
            url = vk_post.post(photo, "\n".join(sources) if plan.info else "", at, group)
            _log({"created_at": int(time.time()), "url": url, "publish_at": at, "file": meme["file"],
                  "base": meme["recipe"]["base"]["key"], "donors": [d["key"] for d in meme["recipe"]["donors"]]})
            print(f"Posted {url}" + (time.strftime(", to be published %Y-%m-%d %H:%M", time.localtime(at)) if at else ""))
        done(n=n + 1, url=url, publish_at=at, image=meme["url"], sources=sources)
    return plan.count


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


def _log(record: dict) -> None:
    with open(memes.OUTPUT / LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def last_scheduled() -> int | None:
    """When the last of the postponed posts made here is published, if that's still ahead."""
    try:
        lines = (memes.OUTPUT / LOG).read_text("utf-8").splitlines()
    except FileNotFoundError:
        return None
    at = max((json.loads(line)["publish_at"] or 0 for line in lines if line.strip()), default=0)
    return at if at > time.time() else None
