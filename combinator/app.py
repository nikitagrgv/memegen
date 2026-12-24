"""Combinator: bakes the usable posts of one or more datasets into one file (bake.py) and makes memes from
it, by hand or by dice: a base post whose text blocks are covered with text blocks of other posts, the
"text donors". The bake is what a meme-making server gets, so what is made here is what it would make.

Run from the project root:
    python -m combinator                    → serves http://127.0.0.1:8767 and opens it in the browser
    python -m combinator --port 9000 --no-browser

Bakes are kept in baked/, one file per input (datasets and their files, options, validation settings),
so baking the same again takes no time; the page lists them, to use, download or delete. The memes are
made and saved to output/ by memes.py. Posts blacklisted as a base or as a donor (blacklist.py) aren't offered as one.
"""
import re
from pathlib import Path

import bake
import blacklist
import compose
import memes
from webui.ban import BanHandler
from webui.server import image_src, serve


class Handler(BanHandler):
    static_dir = Path(__file__).parent / "static"

    def get(self, path, query):
        if path == "/api/bakes":
            return self.send_json(200, {"bakes": bake.list_all(), "options": bake.options_spec(),
                                        "margin": bake.options_spec(compose.MARGIN), "dir": bake.DIR.name})
        if path == "/api/pool":
            return self._pool(query.get("bake", ""))
        if path.startswith("/baked/"):
            m = re.fullmatch(rf"({bake.KEY_RE.pattern}){re.escape(bake.EXT)}", path[len("/baked/"):])
            return m is not None and self.send_file(bake.path_of(m[1]))
        if path.startswith("/output/"):
            file = memes.served_image(path)
            return file is not None and self.send_file(file, cache=True)
        return False

    def post(self, path, body):
        if path == "/api/bake":
            return self.stream(self._bake, body)
        if path == "/api/create":
            try:
                return self.send_json(200, create(body))
            except (ValueError, KeyError, TypeError, IndexError, FileNotFoundError) as e:
                return self.send_json(400, {"error": str(e)})
        return False

    def delete(self, path, query):
        if path == "/api/bake":
            try:
                deleted = [k for k in query.get("keys", "").split(",") if k and bake.delete(k)]
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            return self.send_json(200, {"deleted": deleted})
        return False

    def _bake(self, req: dict) -> None:
        """{"names": [datasets], "options": {bake options}} → status lines, then the bake's info."""
        try:
            info = bake.bake(req.get("names"), req.get("options"),
                             status=lambda text: self.emit(type="status", text=text))
        except (ValueError, FileNotFoundError) as e:
            return self.emit(type="error", message=str(e))
        if not info["cached"]:
            print(f"Baked {info['file']}: {info['posts']} posts of {', '.join(d['name'] for d in info['datasets'])}")
        self.emit(type="result", bake=info)

    def _pool(self, key: str):
        """The bake's posts, for the page."""
        try:
            b = bake.load(key)
            not_base, not_donor = blacklist.numbers(b, "base"), blacklist.numbers(b, "donor")
        except FileNotFoundError as e:
            return self.send_json(404, {"error": str(e)})
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        posts = []
        for i, e in enumerate(b.entries()):
            posts.append({"i": i, "ds": e["dataset"], "key": e["key"], "owner_id": e["owner_id"], "id": e["id"],
                          "src": image_src(e["dataset"], e), "w": e["w"], "h": e["h"],
                          "date": e.get("date"), "likes": e.get("likes"), "no_base": i in not_base,
                          "no_donor": i in not_donor,
                          "blocks": [{"box": bl["box"], "text": bl.get("text")} for bl in e["blocks"]]})
        return self.send_json(200, {"bake": bake.info(b.path), "posts": posts})


def create(req: dict) -> dict:
    """{"bake": key, "base": post, "blocks": [base block ids to replace], "donors": [{"post", "block"}],
    "margin": {compose.MARGIN}} (posts and blocks as numbered in the bake) → memes.create()."""
    return memes.create(bake.load(req["bake"]), req["base"], list(req["blocks"]),
                        [(d["post"], d["block"]) for d in req["donors"]], req.get("margin"))


def main() -> None:
    serve(Handler, "Memebot combinator", 8767)


if __name__ == "__main__":
    main()
