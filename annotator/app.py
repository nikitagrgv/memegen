"""Annotator: finds the text blocks on the images of datasets' single-image posts, and shows them.
Several datasets can be processed in one run (in turns, see process.py).

Run from the project root:
    python -m annotator                     → serves http://127.0.0.1:8766 and opens it in the browser
    python -m annotator --port 9000 --no-browser

Results go to data/<dataset>/annotations.json (see annotations.py). The validation settings
(settings.py) are edited here and used by the combinator and other scripts.
"""
import threading
from pathlib import Path

import annotations
import datasets
import imgutil
import ordering
import settings
from annotator import process
from webui.server import AppHandler, image_src, serve

RUNNING = threading.Lock()  # one processing run at a time: the detector is heavy


class Handler(AppHandler):
    static_dir = Path(__file__).parent / "static"

    def get(self, path, query):
        if path == "/api/annotations":
            return self._annotations(query.get("name", ""))
        if path == "/api/settings":
            return self._settings()
        if path == "/api/reactions":  # of all the datasets, to order posts by: {id: {"title", "icon"}}
            return self.send_json(200, {"reactions": {k: r for m in datasets.list_all()
                                                      for k, r in (m.get("reactions") or {}).items()}})
        return False

    def post(self, path, body):
        if path == "/api/process":
            return self.stream(self._process, body)
        if path == "/api/settings":
            try:
                settings.save(body.get("settings") or {})
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            return self._settings()
        return False

    def _settings(self):
        spec = {k: {"default": d, "min": lo, "max": hi, "label": label, "help": hlp, "integer": isinstance(d, int)}
                for k, (d, lo, hi, label, hlp) in settings.SPEC.items()}
        return self.send_json(200, {"settings": settings.load(), "spec": spec})

    def _annotations(self, name: str):
        """The dataset's single-image posts with their annotation and its validation; how many of the
        other posts there are, by why they aren't annotated ({"several": 12, "video": 3, ...})."""
        try:
            ds = datasets.load(name)
        except FileNotFoundError as e:
            return self.send_json(404, {"error": str(e)})
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        entries, cfg = annotations.load(ds.name), settings.load()
        posts, skipped = [], {}
        for p in ds.posts:
            att = annotations.single_image(p)
            if not att:
                why = annotations.why_not_single(p)
                skipped[why] = skipped.get(why, 0) + 1
                continue
            e = entries.get(annotations.key(p))
            posts.append({"key": annotations.key(p), "owner_id": p["owner_id"], "id": p["id"], "date": p["date"],
                          "likes": p["likes"], "thumb": att.get("thumb"),
                          "src": image_src(ds.name, e, p) if e and "error" not in e else None,
                          "ann": e, "check": annotations.check(e, cfg) if e else None})
        meta = {k: v for k, v in ds.meta.items() if k != "reactions"}
        return self.send_json(200, {"meta": meta, "settings": cfg, "post_count": len(ds.posts), "posts": posts,
                                    "skipped": skipped})

    def _process(self, req: dict) -> None:
        """{"names": [datasets, done in turns], "redo", "retry": [kinds of errors], "keep_images",
        "order": see ordering.py}"""
        if not RUNNING.acquire(blocking=False):
            return self.emit(type="error", message="Already processing (in another tab?)")
        try:
            names = req.get("names")
            if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
                return self.emit(type="error", message="Choose the datasets to process")
            retry = req.get("retry", list(process.RETRY))
            if not isinstance(retry, list) or not set(retry) <= set(imgutil.ERROR_KINDS):
                return self.emit(type="error", message=f"retry: kinds of errors, from {', '.join(imgutil.ERROR_KINDS)}")
            try:
                names = [datasets.load_meta(n)["name"] for n in names]
                order = ordering.check(req.get("order"))
            except (FileNotFoundError, ValueError) as e:
                return self.emit(type="error", message=str(e))
            result = process.run(names, redo=bool(req.get("redo")), retry=frozenset(retry),
                                 keep_images=req.get("keep_images") is not False, order=order,
                                 status=lambda text: self.emit(type="status", text=text),
                                 progress=lambda d, t: self.emit(type="progress", done=d, total=t))
            print(f"Annotated {', '.join(names)}: {result}")
            self.emit(type="result", **result)
        finally:
            RUNNING.release()


def main() -> None:
    serve(Handler, "Memebot annotator", 8766)


if __name__ == "__main__":
    main()
