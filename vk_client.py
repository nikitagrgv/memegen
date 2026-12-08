"""Small VK API client (used by the collector to fetch group walls).

Tokens are never logged and never put in URLs: they are sent in the POST body only,
so they can't leak through error messages or tracebacks.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

API_URL = "https://api.vk.com/method/"
API_VERSION = "5.199"
TOKEN_FILE = Path(__file__).parent / "secret" / "service_token"
PAGE = 100              # wall.get max count per call
MAX_RPS = 3             # VK request rate limit
RETRYABLE = {6, 9, 10}  # too many requests / flood control / internal server error
ATTEMPTS = 5


class VKError(Exception):
    def __init__(self, code: int | None, message: str):
        super().__init__(f"VK API error {code}: {message}" if code is not None else message)
        self.code = code


def read_file_token() -> str | None:
    try:
        return TOKEN_FILE.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


class VK:
    def __init__(self, token: str, rps: float = MAX_RPS):
        self._token = token
        self._interval = 1.0 / rps
        self._lock = threading.Lock()
        self._next_slot = 0.0

    def _wait_slot(self) -> None:
        """Global throttle shared by all threads using this client."""
        with self._lock:
            slot = max(time.monotonic(), self._next_slot)
            self._next_slot = slot + self._interval
        time.sleep(max(0.0, slot - time.monotonic()))

    def call(self, method: str, **params):
        data = urllib.parse.urlencode({**params, "access_token": self._token, "v": API_VERSION}).encode()
        for attempt in range(ATTEMPTS):
            last = attempt == ATTEMPTS - 1
            self._wait_slot()
            try:
                req = urllib.request.Request(API_URL + method, data=data, method="POST")
                with urllib.request.urlopen(req, timeout=60) as resp:
                    body = json.load(resp)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if last:
                    raise VKError(None, f"Network error calling {method}: {type(e).__name__}: {e}") from None
                time.sleep(1 + attempt)
                continue
            err = body.get("error")
            if not err:
                return body["response"]
            code = err.get("error_code")
            if code in RETRYABLE and not last:
                time.sleep(1 + attempt)
                continue
            raise VKError(code, err.get("error_msg", "unknown error"))


# ---------------------------------------------------------------- group link parsing

def parse_group(raw: str) -> dict:
    """Turn whatever the user pasted into wall.get owner params.

    Accepts e.g. https://vk.ru/yaznayumir, vk.com/yaznayumir?w=..., m.vk.com/club123,
    @yaznayumir, yaznayumir, public123, club123, -123, a post link wall-123_456.
    Returns {"domain": ...} or {"owner_id": ...}.
    """
    s = raw.strip()
    s = re.sub(r"^[a-z][a-z0-9+.-]*://", "", s, flags=re.I)  # scheme
    s = re.sub(r"^(?:(?:www|m|new)\.)?(?:vk\.com|vk\.ru|vkontakte\.ru)(?=/|$)", "", s, flags=re.I)
    s = re.split(r"[/?#\s]", s.lstrip("/"), maxsplit=1)[0].lstrip("@")
    if not s:
        raise ValueError("Empty group link")
    if m := re.fullmatch(r"(?:public|club|event)(\d+)", s, re.I):
        return {"owner_id": -int(m[1])}
    if m := re.fullmatch(r"wall(-?\d+)_\d+", s, re.I):
        return {"owner_id": int(m[1])}
    if m := re.fullmatch(r"-?(\d+)", s):
        return {"owner_id": -int(m[1])}
    if m := re.fullmatch(r"id(\d+)", s, re.I):
        return {"owner_id": int(m[1])}
    if re.fullmatch(r"[A-Za-z0-9_.]+", s):
        return {"domain": s.lower()}
    raise ValueError(f"Can't understand the group link: {raw!r}")


# ---------------------------------------------------------------- response simplification

CROPPED = {"o", "p", "q", "r"}  # VK's cropped photo variants


def _sizes(sizes) -> list[dict]:
    out = []
    for s in sizes or []:
        url = s.get("url") or s.get("src")  # doc previews use "src"
        if url and s.get("type") not in CROPPED:
            out.append({"url": url, "w": s.get("width") or 0, "h": s.get("height") or 0})
    return sorted(out, key=lambda s: s["w"])


def _thumb(sizes, min_width: int = 500) -> str | None:
    """Smallest size at least min_width wide, else the largest available."""
    ss = _sizes(sizes)
    return next((s["url"] for s in ss if s["w"] >= min_width), ss[-1]["url"] if ss else None)


def _attachment(a: dict) -> dict:
    t = a.get("type")
    o = a.get(t) or {}
    if t == "photo":
        ss = _sizes(o.get("sizes"))
        big = o.get("orig_photo") or (ss[-1] if ss else {})
        return {"t": "photo", "thumb": _thumb(o.get("sizes")), "full": big.get("url"),
                "w": big.get("w") or big.get("width"), "h": big.get("h") or big.get("height")}
    if t == "video":
        return {"t": "video", "thumb": _thumb(o.get("image")), "title": o.get("title"),
                "duration": o.get("duration"), "url": f"https://vk.com/video{o.get('owner_id')}_{o.get('id')}"}
    if t == "doc":
        prev = ((o.get("preview") or {}).get("photo") or {}).get("sizes")
        return {"t": "doc", "url": o.get("url"), "title": o.get("title"), "ext": o.get("ext"), "thumb": _thumb(prev)}
    if t == "link":
        return {"t": "link", "url": o.get("url"), "title": o.get("title") or o.get("url")}
    if t == "audio":
        return {"t": "audio", "title": f"{o.get('artist', '')} — {o.get('title', '')}"}
    if t == "poll":
        return {"t": "poll", "title": o.get("question"), "votes": o.get("votes")}
    if t == "album":
        return {"t": "album", "title": o.get("title"),
                "url": f"https://vk.com/album{o.get('owner_id')}_{o.get('id')}"}
    if t == "article":
        return {"t": "article", "title": o.get("title"), "url": o.get("url")}
    return {"t": t, "title": o.get("title") or t}


def simplify_post(p: dict) -> dict:
    rx = p.get("reactions")
    out = {
        "id": p["id"],
        "owner_id": p["owner_id"],
        "date": p["date"],
        "text": p.get("text", ""),
        "pinned": bool(p.get("is_pinned")),
        "likes": (p.get("likes") or {}).get("count"),      # total, includes every reaction type
        "comments": (p.get("comments") or {}).get("count", 0),
        "reposts": (p.get("reposts") or {}).get("count", 0),
        "views": (p.get("views") or {}).get("count"),       # missing on old posts
        "rx": {str(i["id"]): i["count"] for i in rx.get("items", [])} if rx else None,
        "atts": [_attachment(a) for a in p.get("attachments", [])],
    }
    if p.get("copy_history"):
        src = p["copy_history"][0]
        out["repost"] = {"owner_id": src.get("owner_id"), "id": src.get("id"), "text": src.get("text", ""),
                         "atts": [_attachment(a) for a in src.get("attachments", [])]}
    return out


def _reaction_types(sets) -> dict:
    out = {}
    for s in sets or []:
        for it in s.get("items", []):
            imgs = sorted((it.get("asset") or {}).get("images", []), key=lambda i: i.get("width", 0))
            icon = next((i["url"] for i in imgs if i.get("width", 0) >= 48), imgs[-1]["url"] if imgs else None)
            out.setdefault(str(it["id"]), {"title": it.get("title"), "icon": icon})
    return out


# ---------------------------------------------------------------- high-level fetchers

def get_group_info(vk: VK, owner: dict) -> dict:
    gid = owner.get("domain") or str(abs(owner["owner_id"]))
    try:
        r = vk.call("groups.getById", group_id=gid, fields="members_count")
    except VKError:
        return {"name": gid}  # e.g. a user's wall, not a group
    groups = r["groups"] if isinstance(r, dict) else r
    g = groups[0]
    return {"id": g["id"], "name": g.get("name"), "screen_name": g.get("screen_name"),
            "photo": g.get("photo_100"), "members": g.get("members_count")}


def fetch_by_id(vk: VK, posts: list[dict]) -> list[dict]:
    """Re-request posts with wall.getById (up to 100 per call); returns simplified posts."""
    out = []
    for i in range(0, len(posts), PAGE):
        r = vk.call("wall.getById", posts=",".join(f"{p['owner_id']}_{p['id']}" for p in posts[i:i + PAGE]))
        out += [simplify_post(p) for p in (r["items"] if isinstance(r, dict) else r)]
    return out


def fetch_all_posts(vk: VK, owner: dict, progress=None, workers: int = 3,
                    since: int | None = None, until: int | None = None, status=None) -> dict:
    """Fetch the wall's posts with since <= date < until (unix times; None = no limit on that side).

    progress(done, total) and status(text) are called from this thread. The wall is newest first,
    so with a period only its pages are fetched: they are found by binary search over the pages.
    """
    pages: dict[int, dict] = {}  # page index → wall.get response

    def page(i: int) -> dict:
        if i not in pages:
            pages[i] = vk.call("wall.get", **owner, count=PAGE, offset=i * PAGE)
        return pages[i]

    def dates(i: int) -> list[int]:  # without the pinned post, which can be from any time
        return [p["date"] for p in page(i).get("items", []) if not p.get("is_pinned")]

    def first_page(cond) -> int:
        """First page for which cond(dates) holds; it must hold for every page after it too."""
        lo, hi = 0, n_pages
        while lo < hi:
            mid = (lo + hi) // 2
            if cond(dates(mid)):
                hi = mid
            else:
                lo = mid + 1
        return lo

    total = page(0).get("count", 0)
    n_pages = max(1, -(-total // PAGE))
    first, last = 0, n_pages - 1
    if (since is not None or until is not None) and status:
        status("Finding the period on the wall…")
    if until is not None:  # skip the pages that are newer than the period
        first = first_page(lambda ds: not ds or min(ds) < until)
    if since is not None:  # and the ones older than it
        last = first_page(lambda ds: not ds or max(ds) < since) - 1

    posts: dict[int, dict] = {}
    reactions: dict[str, dict] = {}

    def absorb(resp):
        for k, v in _reaction_types(resp.get("reaction_sets")).items():
            reactions.setdefault(k, v)
        for p in resp.get("items", []):
            if (since is None or p["date"] >= since) and (until is None or p["date"] < until):
                posts[p["id"]] = simplify_post(p)  # dedupes posts shifted by new posts during the fetch

    wanted = range(first, last + 1)
    todo = [i for i in wanted if i not in pages]
    for resp in pages.values():  # pages the search already fetched (page 0 may hold a pinned post of the period)
        absorb(resp)
    in_range = max(0, min(len(wanted) * PAGE, total - first * PAGE))  # roughly the posts in these pages
    done = len(wanted) - len(todo)
    if progress:
        progress(min(done * PAGE, in_range), in_range)

    ex = ThreadPoolExecutor(workers)
    try:
        futures = [ex.submit(page, i) for i in todo]
        for f in as_completed(futures):
            absorb(f.result())
            done += 1
            if progress:
                progress(min(done * PAGE, in_range), in_range)
    finally:
        ex.shutdown(wait=False, cancel_futures=True)

    # VK sometimes returns a whole wall.get page with like/repost counters dropped or zeroed
    # (seen in practice; the same page is fine on retry). A full comparison of 9276 posts against
    # wall.getById showed every bad value was 0/missing likes (bad reposts only on those posts too),
    # comments/views were never wrong, and non-zero likes always matched. So re-request every post
    # with missing or zero likes by id: cheap, since genuinely zero-like posts are rare.
    for p in fetch_by_id(vk, [p for p in posts.values() if not p["likes"]]):
        posts[p["id"]] = p

    return {"total": total, "reactions": reactions,
            "posts": sorted(posts.values(), key=lambda p: p["date"], reverse=True)}
