"""Shorts: makes vertical videos (TikTok, Shorts, Reels) of memes: a caption on top, under it memes one after another, each
with its funny sound and its transition.

Run from the project root:
    python -m shorts                    → serves http://127.0.0.1:8768 and opens it in the browser
    python -m shorts --port 9000 --no-browser

The memes are made here, as the poster does (poster/process.py), or chosen from those in output/. The sounds are in
sounds.py, the transitions in effects.py, the video in render.py, the page's settings in prefs.py.
"""
import re
import threading
from pathlib import Path

import bake
import memes
from poster import process
from shorts import prefs, render, sounds
from shorts.effects import EFFECTS
from webui.server import AppHandler, serve

# One at a time of each, whatever the number of tabs
MAKING, FETCHING, RENDERING = threading.Lock(), threading.Lock(), threading.Lock()
MEME_RE = re.compile(r"\d{8}-\d{6}-[\w.~-]+\.jpg")


class Handler(AppHandler):
    static_dir = Path(__file__).parent / "static"

    def get(self, path, query):
        if path == "/api/state":
            return self.send_json(200, {"spec": {group: bake.options_spec(s) for group, s in prefs.SPEC.items()},
                                        "prefs": prefs.load(), "sounds": sounds.library(), "videos": render.videos(),
                                        "effects": {k: {"label": e.label, "stretch": e.stretch} for k, e in EFFECTS.items()},
                                        "fps": render.FPS})
        if path == "/api/memes":
            try:
                return self.send_json(200, saved_memes(int(query.get("skip", 0)), int(query.get("count", 60))))
            except ValueError:
                return False
        if path.startswith("/sound/"):
            file = sounds.path_of(path.removeprefix("/sound/"))
            return file is not None and self.send_file(file, cache=True)
        if path.startswith("/output/"):
            file = render.served_video(path) or memes.served_image(path)
            return file is not None and self.send_file(file, cache=True)
        return False

    def post(self, path, body):
        if path == "/api/prefs":
            try:
                return self.send_json(200, prefs.save(body))
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
        if path == "/api/make":
            return self.stream(self._alone, MAKING, "Already making memes", self._make, body)
        if path == "/api/sounds":
            return self.stream(self._alone, FETCHING, "Already fetching sounds", self._fetch, body)
        if path == "/api/render":
            return self.stream(self._alone, RENDERING, "Already making a video", self._render, body)
        return False

    def delete(self, path, query):
        if path == "/api/sound":
            try:
                return self.send_json(200, {"deleted": sounds.remove(query.get("id", ""))})
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
        return False

    # ---------------------------------------------------------------- jobs: lines of progress, then "result" or "error"

    def _alone(self, lock, busy: str, job, req: dict) -> None:
        if not lock.acquire(blocking=False):
            return self.emit(type="error", message=f"{busy} (in another tab?)")
        try:
            job(req)
        except (ValueError, FileNotFoundError) as e:
            self.emit(type="error", message=str(e))
        finally:
            lock.release()

    def _status(self, text: str) -> None:
        self.emit(type="status", text=text)

    def _progress(self, done: int, total: int) -> None:
        self.emit(type="progress", done=done, total=total)

    def _make(self, req: dict) -> None:
        """{"names", "base", "donors", "margin", "count"}, as the poster's → a "meme" line for each."""
        n = process.make(req.get("names"), req.get("base"), req.get("donors"), req.get("margin"), req.get("count"),
                         status=self._status, done=lambda **meme: self.emit(type="meme", **meme))
        self.emit(type="result", memes=n)

    def _fetch(self, req: dict) -> None:
        """{"sources", "count", "replace"} → "result" with the problems there were and all the sounds there are now."""
        result = sounds.refresh(req.get("sources"), req.get("count"), bool(req.get("replace")), self._status, self._progress)
        self.emit(type="result", **result, sounds=sounds.library())

    def _render(self, req: dict) -> None:
        """{"memes": [{"file", "sound", "effect"}], "caption", "video": {render.VIDEO}} → "result" with the video."""
        video = render.render(req.get("memes"), req.get("caption", ""), req.get("video"), self._status, self._progress)
        self.emit(type="result", video=video, sounds=sounds.library())


def saved_memes(skip: int, count: int) -> dict:
    """The memes in output/, the newest first: {"files", "total"}."""
    files = sorted((p.name for p in memes.OUTPUT.glob("*.jpg") if MEME_RE.fullmatch(p.name)), reverse=True)
    return {"files": files[max(0, skip):][:max(0, count)], "total": len(files)}


def main() -> None:
    serve(Handler, "Memebot shorts", 8768)


if __name__ == "__main__":
    main()
