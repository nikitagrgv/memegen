"""Blacklister: which posts are never used in memes, as a base or as a text donor (blacklist.py). Shows those that are banned,
finds others by the text on the picture, by a link, or by a meme made of them, and bans them or allows them again. Memes made
before a ban stay in output/ until they're deleted here.

Run from the project root:
    python -m blacklister                   → serves http://127.0.0.1:8769 and opens it in the browser
    python -m blacklister --port 9000 --no-browser

The combinator, the poster and the shorts take the lists into account from the next meme on, no need to restart them.
Finding the posts is in posts.py.
"""
import re
import threading
from pathlib import Path

import blacklist
import memes
from blacklister import posts
from webui.ban import BanHandler, banned, check_files
from webui.server import image_src, serve

SHOW = ("banned", *blacklist.FILES, "all")
_MEME = re.compile(r"(\d{8}-\d{6}-[\w.~-]+)\.(?:jpg|json)\b")  # a meme's file, maybe in an address


class Handler(BanHandler):
    static_dir = Path(__file__).parent / "static"

    def get(self, path, query):
        try:
            if path == "/api/posts":  # ?q=, &show=, &skip=, &count=
                return self.send_json(200, find(query.get("q", ""), query.get("show", "banned"),
                                                int(query.get("skip", 0)), int(query.get("count", 48))))
            if path == "/api/same":  # ?post=<key>
                index = posts.load()
                found = index.same(blacklist.post_key(query.get("post", "")))
                return self.send_json(200, {"posts": [_shown(index, p) for p in found], "total": len(found), "banned": banned()})
            if path == "/api/memes":  # ?skip=, &count=
                files, skip = memes.saved(), max(0, int(query.get("skip", 0)))
                return self.send_json(200, {"files": files[skip:skip + max(0, int(query.get("count", 60)))], "total": len(files)})
            if path == "/api/made":
                return self.send_json(200, {"memes": memes.made_of_banned()})
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        if path.startswith("/output/"):
            file = memes.served_image(path)
            return file is not None and self.send_file(file, cache=True)
        return False

    def post(self, path, body):
        if path == "/api/delete_made":  # {"files": those of /api/made to delete}
            try:
                return self.send_json(200, delete_made(body.get("files")))
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
        return False


def delete_made(files) -> dict:
    """Delete these memes, if they're made of banned posts (memes.made_of_banned()); any others are left alone, as a post may
    have been allowed again meanwhile.
    → {"deleted": how many, "failed": how many couldn't be, "memes": all those there are still}"""
    deleted = failed = 0
    for file in [m["file"] for m in memes.made_of_banned(check_files(files))]:
        try:
            memes.delete(file)
            deleted += 1
        except OSError as e:  # open in some program
            print(f"Couldn't delete output/{file}: {e}")
            failed += 1
    print(f"Deleted {deleted} memes made of banned posts")
    return {"deleted": deleted, "failed": failed, "memes": memes.made_of_banned()}


def find(q: str, show: str = "banned", skip: int = 0, count: int = 48) -> dict:
    """q: a meme (its file or address) → the posts it's made of; a post (as for blacklist.py) → that one; those whatever is
    to be shown. Any other text → the posts that have it on the picture, "" → all of them; show: "banned", or only those banned
    as "base" or "donor", or "all": then it's count of them after the first skip; the others are given all at once, as the
    lists may change while they're looked through.
    → {"posts": [see _shown()], "total", "banned": see banned(), "meme": {"file", "url"}, if q is one}. ValueError for bad input."""
    if show not in SHOW:
        raise ValueError(f"show is one of {', '.join(SHOW)}")
    index, lists, meme = posts.load(), banned(), None
    if made_of := _made_of(q):
        file, used = made_of
        meme = {"file": file, "url": f"/output/{file}"}
        found = [{**_shown(index, index.get(key)), "used": roles} for key, roles in used.items()]
    elif key := _key(q):
        found = [_shown(index, index.get(key))]
    else:
        if show == "all":
            all_found = index.search(q)
        else:  # the last ones banned first
            keys = dict.fromkeys(k for role in blacklist.FILES if show in (role, "banned") for k in reversed(lists[role]))
            all_found, skip, count = index.search(q, [index.get(k) for k in keys]), 0, len(keys)
        page = all_found[max(0, skip):][:max(0, count)]
        return {"posts": [_shown(index, p) for p in page], "total": len(all_found), "banned": lists}
    return {"posts": found, "total": len(found), "banned": lists, **({"meme": meme} if meme else {})}


def _key(q: str) -> str | None:
    try:
        return blacklist.post_key(q)
    except ValueError:
        return None


def _made_of(q: str) -> tuple[str, dict[str, list[str]]] | None:
    """A meme's file and memes.made_of() it. None if q isn't a meme, or its recipe is gone (the base is in the name still)."""
    m = _MEME.search(q)
    used = memes.made_of(f"{m[1]}.jpg") if m else None
    return (f"{m[1]}.jpg", used) if used else None


def _shown(index: posts.Index, p: dict) -> dict:
    """What the page needs of a post: "src" is its picture's address, "same" how many others have the same text."""
    return {**{k: p[k] for k in ("key", "owner_id", "id", "ds", "texts", "problem")}, "w": p.get("w"), "h": p.get("h"),
            "src": image_src(p["ds"], p) if p.get("w") else None, "same": len(index.same(p["key"]))}


def main() -> None:
    threading.Thread(target=posts.load, daemon=True).start()  # takes a few seconds: may as well begin before the page asks
    serve(Handler, "Memebot blacklister", 8769)


if __name__ == "__main__":
    main()
