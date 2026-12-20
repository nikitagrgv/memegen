"""Posts never to be used as a meme's base. They still give away their text, as donors.

    python blacklist.py                           → lists them
    python blacklist.py POST [POST ...]           → adds these

A POST is a link to it in VK, its key (<owner_id>_<id>), or a meme whose base it is: the meme's file in output/ or
its address in an app, e.g. http://localhost:10889/output/20261220-101500--1_23.jpg

They are kept in data/base_blacklist.txt, a post per line, written in any of these ways; what's after a # is a
comment. To allow a post again, delete its line. The file is read anew for every run of the poster and every meme of
the combinator, so the apps needn't be restarted.

It's the post that is banned, not the picture: the same picture in another post needs a line of its own.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import datasets

FILE = "base_blacklist.txt"
# the key alone, in a link (…wall-1_23), or in a meme's file name (memes.py: <time>-<base post>.jpg)
_POST = re.compile(r"(?:^|wall|\b\d{8}-\d{6}-)(-?\d+_\d+)(?!\d)")


def _file() -> Path:
    return datasets.DATA_DIR / FILE


def post_key(text: str) -> str:
    """The key of the post written as above; ValueError if it isn't one."""
    m = _POST.search(text.strip())
    if not m:
        raise ValueError(f"Not a post or a meme: {text.strip()!r}")
    return m[1]


def load() -> set[str]:
    """The keys of the blacklisted posts. ValueError for a line that isn't a post: better than not banning it silently."""
    try:
        lines = _file().read_text("utf-8-sig").splitlines()
    except FileNotFoundError:
        return set()
    out = set()
    for n, line in enumerate(lines, 1):
        if line := line.partition("#")[0].strip():
            try:
                out.add(post_key(line))
            except ValueError as e:
                raise ValueError(f"{_file().name}, line {n}: {e}") from None
    return out


def add(post: str) -> tuple[str, bool]:
    """Blacklist this post → its key, and whether it's new there."""
    key = post_key(post)
    if key in load():
        return key, False
    path = _file()
    old = path.read_text("utf-8-sig") if path.is_file() else ""
    path.parent.mkdir(exist_ok=True)
    path.write_text(old + ("\n" if old and not old.endswith("\n") else "") + key + "\n", "utf-8")
    return key, True


def numbers(b) -> set[int]:
    """The blacklisted posts that are in this bake (bake.Bake), as numbered there: for its random_meme(not_base=…)."""
    return {b.find(*map(int, key.split("_"))) for key in load()} - {None}


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(prog="python blacklist.py", description="Posts never to be used as a meme's base")
    ap.add_argument("posts", nargs="*", metavar="POST", help="a link to the post, its key, or a meme made on it")
    args = ap.parse_args()
    try:
        for post in args.posts:
            key, new = add(post)
            print(f"{'Blacklisted' if new else 'Already blacklisted'}: https://vk.com/wall{key}")
        if not args.posts:
            print("\n".join(f"https://vk.com/wall{key}" for key in sorted(load())) or "No post is blacklisted")
    except ValueError as e:
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
