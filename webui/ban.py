"""Banning posts (blacklist.py) from the apps that make memes: a Handler of these serves what the window of base.js,
openBan(), asks for. Apart from server.py, as this needs what memes are made with, and the collector does without it.

    /api/banned                      the lists
    /api/made_of?meme=<file>         the posts a meme in output/ is made of
    POST /api/ban                    ban a post or allow it again, see ban()
    POST /api/made_of_banned         {"files": memes in output/} → those of them that are made of banned posts
"""
from __future__ import annotations

import annotations
import bake
import blacklist
import memes
from webui.server import AppHandler, image_src


class BanHandler(AppHandler):
    def _get_shared(self, path: str, query: dict) -> bool:
        if path not in ("/api/banned", "/api/made_of"):
            return super()._get_shared(path, query)
        return self._answer(lambda: {"banned": banned(), **({"posts": posts_of(query.get("meme", ""))} if path == "/api/made_of" else {})})

    def _post_shared(self, path: str, body: dict) -> bool:
        if path == "/api/ban":
            return self._answer(lambda: ban(body))
        if path == "/api/made_of_banned":
            return self._answer(lambda: {"memes": memes.made_of_banned(check_files(body.get("files")))})
        return super()._post_shared(path, body)

    def _answer(self, get) -> bool:
        """What get() returns, or what it says is wrong."""
        try:
            return self.send_json(200, get())
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})


def banned() -> dict[str, list[str]]:
    """The keys of the banned posts, by what they're banned as."""
    return {role: blacklist.load(role) for role in blacklist.FILES}


def ban(req: dict) -> dict:
    """{"post", "role": "base" or "donor", "banned": whether it's to be} → {"banned": see banned()}"""
    post, role, on = req.get("post"), req.get("role"), req.get("banned")
    if not isinstance(post, str) or not isinstance(role, str) or not isinstance(on, bool):
        raise ValueError("Say which post, its role, and whether it's banned")
    key, changed = (blacklist.add if on else blacklist.remove)(post, role)
    if changed:
        print(f"{'Banned' if on else 'Allowed again'} as a {role}: https://vk.com/wall{key}")
    return {"banned": banned()}


def check_files(files) -> list[str]:
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        raise ValueError("Say which memes")
    return files


def posts_of(file: str) -> list[dict]:
    """The posts a meme in output/ is made of, for the page, the base first: [{"key", "owner_id", "id", "used": ["base", "donor 1",
    …], "ds", "src": the picture's address, "w", "h", "boxes": of the text that was replaced or taken}]; what isn't known is
    None or empty. ValueError if there's no such meme."""
    path = memes.served_image(f"/output/{file}")
    if not path or not path.is_file():
        raise ValueError(f"There is no meme {file} in output/")
    recipe, out = memes.recipe(file), {}
    if not recipe:  # the base is in the name still
        return [_post(blacklist.post_key(file), "base", None)]
    parts = [("base", recipe["base"], recipe.get("bake"))]
    parts += [(f"donor {n}", d, recipe.get("donor_bake") or recipe.get("bake")) for n, d in enumerate(recipe["donors"], 1)]
    for used, part, key in parts:
        p = _post(part["key"], used, part.get("dataset"), *_entry(part, key))
        if p["key"] in out:
            out[p["key"]]["used"] += p["used"]
            out[p["key"]]["boxes"] += p["boxes"]
        else:
            out[p["key"]] = p
    return list(out.values())


def _post(key: str, used: str, ds: str | None, entry: dict | None = None, boxes: list | None = None) -> dict:
    owner_id, post_id = map(int, key.split("_"))
    e = entry or {}
    return {"key": key, "owner_id": owner_id, "id": post_id, "used": [used], "ds": ds, "w": e.get("w"), "h": e.get("h"),
            "src": image_src(ds, e) if e else None, "boxes": boxes or []}


def _entry(part: dict, key: str | None) -> tuple[dict | None, list]:
    """The entry of a post in a recipe, and the boxes of its blocks that were used: from the bake, or if that's deleted, from
    the dataset's annotations, whose blocks have other numbers."""
    try:
        e = bake.load(key).entry(part["post"])
        if e["key"] == part["key"]:
            return e, [e["blocks"][i]["box"] for i in part.get("blocks", [part.get("block")])]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        pass
    try:
        e = annotations.load(part["dataset"]).get(part["key"])
    except (OSError, ValueError, KeyError):
        e = None
    return (e if e and "error" not in e else None), []
