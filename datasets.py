"""Datasets of collected VK posts, stored in data/<name>/.

The collector (python -m collector) creates them; other scripts read them:

    import datasets
    for name in datasets.names():
        ds = datasets.load(name)
        print(ds.name, ds.meta["group"].get("name"), len(ds.posts))

Or run `python datasets.py` to list them.

One dataset is one folder:
    data/<name>/meta.json         small: where the posts came from and when (see below)
    data/<name>/posts.json        list of posts, newest first, one post per line
    data/<name>/annotations.json  text found on the images (annotations.py, made by the annotator)
    data/<name>/images/           the images the annotator downloaded
    data/<name>/memes/            what the combinator made
Fetching the dataset again only replaces meta.json and posts.json; deleting it removes the whole folder.

meta.json:
    format          FORMAT of the files
    source          the group link as it was entered
    owner_id        wall owner (negative for groups); a post is https://vk.com/wall{owner_id}_{id}
    group           {id, name, screen_name, photo, members}, or just {name} for a user's wall
    fetched_at      unix time
    fetch_seconds   how long the fetch took
    period          {"since", "until"}: only posts with since <= date < until were fetched (unix times,
                    None = no limit on that side; both None = the whole wall)
    wall_total      posts on the wall according to VK
    post_count      posts saved (len(posts))
    reactions       {reaction id: {title, icon}}: the names of the ids used in post["rx"]
load_meta() / load() also add "name": the dataset's name (the folder name).

A post (built by vk_client.simplify_post):
    id, owner_id    see owner_id above
    date            unix time
    text            "" when there is none
    pinned          bool
    likes           total of all reaction types; None if VK didn't say
    comments, reposts
    views           None on old posts
    rx              {reaction id: count}, or None
    atts            attachments, each {"t": type, ...}:
                      photo: thumb, full, w, h          video: thumb, title, duration, url
                      doc: url, title, ext, thumb       link, article, album: url, title
                      audio: title                      poll: title, votes
    repost          only on reposts: {owner_id, id, text, atts} of the original post
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
META = "meta.json"
POSTS = "posts.json"
FORMAT = 1
NAME_MAX = 64

_NAME_RE = re.compile(r"[^\W_][\w .-]*")  # starts with a letter or digit
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


@dataclass
class Dataset:
    name: str
    meta: dict
    posts: list[dict]


def check_name(name: str) -> str:
    """Return the name without surrounding spaces, or raise ValueError saying what's wrong with it."""
    name = (name or "").strip()
    if not name:
        raise ValueError("Dataset name is empty")
    if len(name) > NAME_MAX:
        raise ValueError(f"Dataset name is longer than {NAME_MAX} characters")
    if not _NAME_RE.fullmatch(name) or name.endswith("."):
        raise ValueError(f"Bad dataset name {name!r}: use letters, digits, spaces and - _ . "
                         "and start with a letter or digit")
    if name.split(".")[0].rstrip().upper() in _RESERVED:
        raise ValueError(f"Bad dataset name {name!r}: it's a reserved file name on Windows")
    return name


def _folders() -> list[Path]:
    try:
        return [d for d in DATA_DIR.iterdir() if d.is_dir()]
    except FileNotFoundError:
        return []


def folder(name: str) -> Path:
    """The dataset's folder (ValueError for a bad name). Names are case-insensitive, as folder names
    on Windows are, so an existing folder that differs only in case is the same dataset on every OS."""
    name = check_name(name)
    key = name.casefold()
    return next((d for d in _folders() if d.name.casefold() == key), DATA_DIR / name)


def names() -> list[str]:
    """Names of all datasets, sorted."""
    return sorted((d.name for d in _folders() if (d / META).is_file()), key=str.casefold)


def exists(name: str) -> bool:
    return (folder(name) / META).is_file()


def load_meta(name: str) -> dict:
    d = folder(name)
    try:
        meta = json.loads((d / META).read_text("utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"There is no dataset {name!r}") from None
    return {**meta, "name": d.name}


def load_posts(name: str) -> list[dict]:
    return json.loads((folder(name) / POSTS).read_text("utf-8"))


def load(name: str) -> Dataset:
    meta = load_meta(name)
    return Dataset(meta["name"], meta, load_posts(meta["name"]))


def list_all() -> list[dict]:
    """Meta of every dataset, sorted by name. Unreadable datasets are skipped."""
    out = []
    for n in names():
        try:
            out.append(load_meta(n))
        except (OSError, ValueError):
            pass
    return out


def save(name: str, meta: dict, posts: list[dict]) -> str:
    """Create or replace a dataset. Returns its name as stored: an existing dataset's name wins
    over one that differs only in case."""
    d = folder(name)
    d.mkdir(parents=True, exist_ok=True)
    meta = {"format": FORMAT, **{k: v for k, v in meta.items() if k != "name"}, "post_count": len(posts)}
    # Posts first: a dataset counts as existing once its meta.json is there.
    _write(d / POSTS, "[\n" + ",\n".join(json.dumps(p, ensure_ascii=False) for p in posts) + "\n]\n")
    _write(d / META, json.dumps(meta, ensure_ascii=False, indent=1) + "\n")
    return d.name


def delete(name: str) -> bool:
    """Delete the dataset's whole folder. False if there was nothing to delete."""
    d = folder(name)
    if not d.is_dir():
        return False
    shutil.rmtree(d)
    return True


def _write(path: Path, text: str) -> None:
    """Write via a temp file, so a crash never leaves a half-written file behind."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, "utf-8")
    os.replace(tmp, path)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(errors="replace")  # Windows consoles can't print every character
    metas = list_all()
    for m in metas:
        when = datetime.fromtimestamp(m.get("fetched_at") or 0).strftime("%Y-%m-%d %H:%M")
        print(f"{m['name']:<24} {m.get('post_count', 0):>7} posts  {when}  {(m.get('group') or {}).get('name', '')}")
    if not metas:
        print(f"No datasets in {DATA_DIR}")
