"""Putting a dataset's posts in order: by anything the collector's page can sort them by, or at random.

    import datasets, ordering
    posts = ordering.arrange(datasets.load("memes").posts, {"by": "reposts/views"})   # the highest first

An order is a dict; what it doesn't have is as in DEFAULT:
    by      "date"
            "random"
            "likes", "comments", "reposts", "views"
            "reposts/views" or another ratio of two of those
            "rx:<id>"       reactions of that type (the ids are in meta["reactions"])
            "outstanding"   the post's metric ÷ its mean over the n posts before and the n after it (by time)
    desc    the highest (or newest) first, else the lowest (oldest)
    metric  for "outstanding": a count, a ratio or a reaction type as above
    n       for "outstanding"
Posts without a value (old posts have no views, a ratio can divide by 0) come last; equal ones newest first.

The collector's page sorts by itself, in the same way: outstanding() and resort() in collector/static/app.js.
The names of the keys for the pages: buildMetrics() and fillSortSelects() in webui/static/base.js.
"""
from __future__ import annotations

import math
import random
import re

COUNTS = ("likes", "comments", "reposts", "views")
DEFAULT = {"by": "date", "desc": True, "metric": "likes", "n": 10}
MAX_N = 1000
_METRIC = re.compile(rf"(?:{'|'.join(COUNTS)})(?:/(?:{'|'.join(COUNTS)}))?|rx:\d+")


def check(order: dict | None) -> dict:
    """The whole order, defaults for what isn't given; ValueError if it's bad."""
    if not isinstance(order or {}, dict) or not set(order or {}) <= set(DEFAULT):
        raise ValueError(f"An order has {', '.join(DEFAULT)}")
    o = {**DEFAULT, **(order or {})}
    is_metric = lambda k: isinstance(k, str) and _METRIC.fullmatch(k)
    if o["by"] not in ("date", "random", "outstanding") and not is_metric(o["by"]):
        raise ValueError(f"Can't order posts by {o['by']!r}")
    if not is_metric(o["metric"]):
        raise ValueError(f"Can't compare posts by {o['metric']!r}")
    if not isinstance(o["desc"], bool):
        raise ValueError("desc must be true or false")
    if isinstance(o["n"], bool) or not isinstance(o["n"], int) or not 1 <= o["n"] <= MAX_N:
        raise ValueError(f"The number of neighbor posts must be from 1 to {MAX_N}")
    return o


def arrange(posts: list[dict], order: dict | None = None, rng: random.Random | None = None) -> list[dict]:
    """The posts in this order, as a new list. Give all posts of the dataset: "outstanding" compares neighbors."""
    o = check(order)
    if o["by"] == "random":
        return (rng or random).sample(posts, len(posts))
    if o["by"] == "date":
        return sorted(posts, key=lambda p: p["date"], reverse=o["desc"])
    values = _outstanding(posts, o["metric"], o["n"]) if o["by"] == "outstanding" else [_value(p, o["by"]) for p in posts]
    newest = sorted(range(len(posts)), key=lambda i: posts[i]["date"], reverse=True)
    valued = sorted((i for i in newest if values[i] is not None), key=lambda i: values[i], reverse=o["desc"])
    return [posts[i] for i in valued + [i for i in newest if values[i] is None]]


def _value(post: dict, metric: str) -> float | None:
    if metric.startswith("rx:"):  # VK leaves "rx" out when there are no reactions
        rx = post.get("rx") or (None if post.get("likes") is None else {})
        return None if rx is None else rx.get(metric[3:], 0)
    a, _, b = metric.partition("/")
    if not b:
        return post.get(a)
    return None if post.get(a) is None or not post.get(b) else post[a] / post[b]


def _outstanding(posts: list[dict], metric: str, n: int) -> list[float | None]:
    by_time = sorted(range(len(posts)), key=lambda i: (posts[i]["date"], posts[i]["id"]))
    values = [_value(posts[i], metric) for i in by_time]
    known, out = [v or 0 for v in values], [None] * len(posts)
    has = [v is not None for v in values]
    for at, (i, v) in enumerate(zip(by_time, values)):
        lo, hi = max(0, at - n), at + n + 1
        count = sum(has[lo:at]) + sum(has[at + 1:hi])
        if v is None or not count:
            continue
        mean = (sum(known[lo:at]) + sum(known[at + 1:hi])) / count
        out[i] = v / mean if mean > 0 else math.inf if v > 0 else None
    return out
