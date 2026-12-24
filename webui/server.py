"""What the local web apps (collector, annotator, combinator, poster, shorts, blacklister) share: a request handler with the
safety checks, JSON / NDJSON helpers and file serving, and serve() to run an app.

Every app serves:
    /                       its static/index.html; also /app.js and /style.css from its static/
    /base.css, /base.js     shared page code from webui/static/
    /api/datasets           the saved datasets (meta without posts)
    /files/<dataset>/...    images inside a dataset folder: images/<file>, memes/<file>
"""
import argparse
import json
import os
import re
import sys
import threading
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import annotations
import datasets

BASE_STATIC = Path(__file__).parent / "static"
DISCONNECTED = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
CTYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
    ".mp4": "video/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".opus": "audio/ogg",
    ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac",
}
DATA_FILE_RE = re.compile(r"(?:images|memes)/[\w.-]+\.(?:jpg|png|webp|gif)")


class AppHandler(BaseHTTPRequestHandler):
    static_dir: Path  # the app's own static folder

    # ---------------------------------------------------------------- overridden by the apps
    # Each returns False when it has no such route (→ 404).

    def get(self, path: str, query: dict) -> bool:
        return False

    def post(self, path: str, body: dict) -> bool:
        return False

    def delete(self, path: str, query: dict) -> bool:
        return False

    # ---------------------------------------------------------------- dispatch

    def do_GET(self):
        self._dispatch(lambda path, query: self._get_shared(path, query) or self.get(path, query))

    def do_DELETE(self):
        # DELETE always needs a CORS preflight, so other websites can't call this.
        self._dispatch(self.delete)

    def do_POST(self):
        # Requiring JSON forces a CORS preflight, so other websites can't post here.
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.send_error(415)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.send_error(400)
        self._dispatch(lambda path, query: self._post_shared(path, body) or self.post(path, body))

    def _dispatch(self, handler) -> None:
        # Blocks DNS-rebinding: only accept requests addressed to localhost.
        if (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return self.send_error(403)
        url = urllib.parse.urlsplit(self.path)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if not handler(url.path, query):
                self.send_error(404)
        except DISCONNECTED:
            pass
        except Exception as e:
            traceback.print_exc()
            try:
                self.send_json(500, {"error": f"{type(e).__name__}: {e}"})
            except Exception:
                pass  # the response had already started

    def _get_shared(self, path: str, query: dict) -> bool:
        if path in ("/", "/app.js", "/style.css"):
            return self.send_file(self.static_dir / ("index.html" if path == "/" else path[1:]))
        if path in ("/base.js", "/base.css"):
            return self.send_file(BASE_STATIC / path[1:])
        if path == "/api/datasets":
            # reaction types are only needed to show a loaded dataset
            self.send_json(200, {"datasets": [{k: v for k, v in m.items() if k != "reactions"}
                                              for m in datasets.list_all()]})
            return True
        if path.startswith("/files/"):
            _, _, name, rel = path.split("/", 3) + [""] * (4 - len(path.split("/", 3)))
            name, rel = urllib.parse.unquote(name), urllib.parse.unquote(rel)
            if not DATA_FILE_RE.fullmatch(rel):
                return False
            try:
                return self.send_file(datasets.folder(name) / rel, cache=True)
            except ValueError:
                return False
        return False

    def _post_shared(self, path: str, body: dict) -> bool:
        return False  # see ban.py

    # ---------------------------------------------------------------- responses

    def send_body(self, code: int, body: bytes, ctype: str, cache: bool = False, headers: dict | None = None) -> None:
        self.send_response(code)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code: int, obj) -> bool:
        self.send_body(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        return True

    def send_file(self, path: Path, cache: bool = False) -> bool:
        """False if there is no such file (→ 404). A part of it if that's asked for: a video can't be wound without it."""
        try:
            body = path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return False
        ctype, size = CTYPES.get(path.suffix.lower(), "application/octet-stream"), len(body)
        part = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        first, last = (int(part[1]), min(int(part[2] or size), size - 1)) if part else (0, -1)
        if first <= last:
            self.send_body(206, body[first:last + 1], ctype, cache, {"Content-Range": f"bytes {first}-{last}/{size}"})
        else:
            self.send_body(200, body, ctype, cache, {"Accept-Ranges": "bytes"})
        return True

    def stream(self, job, *args) -> bool:
        """Respond with NDJSON: job(*args) sends lines with self.emit(...) (progress, then a "result").
        Unexpected errors become an "error" line; a closed page stops the job at its next emit()."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            job(*args)
        except DISCONNECTED:
            print("Page disconnected, stopped.")
        except Exception as e:
            traceback.print_exc()
            try:
                self.emit(type="error", message=f"{type(e).__name__}: {e}")
            except DISCONNECTED:
                pass
        return True

    def emit(self, **msg) -> None:
        self.wfile.write(json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
        self.wfile.flush()

    def log_request(self, code="-", size="-"):
        if str(code)[:1] in "45":  # only failures: pages load many images
            super().log_request(code, size)


def image_src(name: str, entry: dict, post: dict | None = None) -> str | None:
    """Address of an annotated post's image for a page: its local copy if it's kept, else its VK address."""
    if annotations.local_image(name, entry):
        return f"/files/{urllib.parse.quote(name)}/{urllib.parse.quote(entry['image'])}"
    return annotations.image_url(entry, post)


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets two servers share a port silently; we want a clear failure instead.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def serve(handler: type[AppHandler], title: str, port: int) -> None:
    """Run an app: python -m <app> [--port N] [--no-browser]."""
    sys.stdout.reconfigure(errors="replace")  # Windows consoles can't print every character
    ap = argparse.ArgumentParser(prog=f"python -m {handler.__module__.split('.')[0]}")
    ap.add_argument("--port", type=int, default=port)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    try:
        srv = Server(("127.0.0.1", args.port), handler)
    except OSError:
        srv = Server(("127.0.0.1", 0), handler)  # port busy → any free port
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"{title}: {url}   (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
