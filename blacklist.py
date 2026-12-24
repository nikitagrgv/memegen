"""Posts never to be used in memes: as the base, or as a text donor. That's two lists, as a post may be no good for one
and fine for the other: a post banned as a base still gives away its text, until it's banned as a donor too.

    python blacklist.py                             → lists them
    python blacklist.py POST [POST ...]             → bans these as a base
    python blacklist.py --donor POST [POST ...]     → bans these as a donor
    python blacklist.py --remove [--donor] POST …   → allows these again

The blacklister app (python -m blacklister) does the same, and finds the posts by their text or by a meme. The apps that
make memes can ban the posts of a meme too (webui/ban.py).

A POST is a link to it in VK, its key (<owner_id>_<id>), or a meme whose base it is: the meme's file in output/ or
its address in an app, e.g. http://localhost:10889/output/20261220-101500--1_23.jpg

They are kept in data/base_blacklist.txt and data/donor_blacklist.txt, a post per line, written in any of these ways;
what's after a # is a comment. The files may be edited by hand. They are read anew for every meme, so the apps needn't be
restarted.

It's the post that is banned, not the picture: the same picture in another post needs a line of its own.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import threading
from pathlib import Path

import datasets

FILES = {"base": "base_blacklist.txt", "donor": "donor_blacklist.txt"}  # what a post is banned as → the list
# the key alone, in a link (…wall-1_23), or in a meme's file name (memes.py: <time>-<base post>.jpg)
_POST = re.compile(r"(?:^|wall|\b\d{8}-\d{6}-)(-?\d+_\d+)(?!\d)")
_changing = threading.Lock()


def _file(role: str) -> Path:
    if role not in FILES:
        raise ValueError(f"A post is banned as {' or '.join(FILES)}, not {role!r}")
    return datasets.DATA_DIR / FILES[role]


def post_key(text: str) -> str:
    """The key of the post written as above; ValueError if it isn't one."""
    m = _POST.search(text.strip())
    if not m:
        raise ValueError(f"Not a post or a meme: {text.strip()!r}")
    return m[1]


def _lines(role: str) -> list[tuple[str, str | None]]:
    """The list's lines, each with the key of its post (None: a comment, or empty). ValueError for a line that isn't a
    post: better than not banning it silently."""
    try:
        lines = _file(role).read_text("utf-8-sig").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for n, line in enumerate(lines, 1):
        post = line.partition("#")[0].strip()
        try:
            out.append((line, post_key(post) if post else None))
        except ValueError as e:
            raise ValueError(f"{_file(role).name}, line {n}: {e}") from None
    return out


def _save(role: str, lines: list[str]) -> None:
    path = _file(role)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(f"{line}\n" for line in lines), "utf-8")
    os.replace(tmp, path)


def load(role: str) -> list[str]:
    """The keys of the posts banned as this ("base" or "donor"), each once, in the order they were added. ValueError
    if the file has a line that isn't a post."""
    return list(dict.fromkeys(key for _, key in _lines(role) if key))


def add(post: str, role: str) -> tuple[str, bool]:
    """Ban this post as a base or a donor → its key, and whether it's new there."""
    key = post_key(post)
    with _changing:
        lines = _lines(role)
        new = key not in (k for _, k in lines)
        if new:
            _save(role, [line for line, _ in lines] + [key])
    return key, new


def remove(post: str, role: str) -> tuple[str, bool]:
    """Allow this post again as a base or a donor → its key, and whether it was banned. The other lines stay as they are."""
    key = post_key(post)
    with _changing:
        lines = _lines(role)
        kept = [line for line, k in lines if k != key]
        if len(kept) < len(lines):
            _save(role, kept)
    return key, len(kept) < len(lines)


def numbers(b, role: str) -> set[int]:
    """The posts banned as this that are in this bake (bake.Bake), as numbered there: for its random_meme(not_base=…,
    not_donors=…)."""
    return {b.find(*map(int, key.split("_"))) for key in load(role)} - {None}


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(prog="python blacklist.py", description="Posts never to be used in memes, as a base or as a text donor")
    ap.add_argument("posts", nargs="*", metavar="POST", help="a link to the post, its key, or a meme made on it")
    ap.add_argument("--donor", action="store_true", help="ban it as a text donor, not as a base")
    ap.add_argument("--remove", action="store_true", help="allow it again")
    args = ap.parse_args()
    if args.remove and not args.posts:
        ap.error("--remove needs a POST")
    role = "donor" if args.donor else "base"
    try:
        for post in args.posts:
            key, changed = (remove if args.remove else add)(post, role)
            what = ("Allowed again" if changed else "Wasn't banned") if args.remove else "Banned" if changed else "Already banned"
            print(f"{what} as a {role}: https://vk.com/wall{key}")
        for role in FILES if not args.posts else ():
            print("\n  ".join([f"Never a {role}:"] + ([f"https://vk.com/wall{key}" for key in load(role)] or ["no posts"])))
    except ValueError as e:
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
