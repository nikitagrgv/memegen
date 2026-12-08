"""Collector: a local web UI that fetches VK group walls into datasets and lets you browse them.

Run from the project root:
    python -m collector                     → serves http://127.0.0.1:8765 and opens it in the browser
    python -m collector --port 9000 --no-browser

Datasets are saved to data/<name>/ (see datasets.py), where other scripts read them.
The API token stays in this process: the page only sends an optional override,
and the default token is read from secret/service_token on the server side.
"""
import argparse
import json
import os
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import datasets
from vk_client import VK, VKError, fetch_all_posts, get_group_info, parse_group, read_file_token

STATIC = Path(__file__).parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
DISCONNECTED = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


class Handler(BaseHTTPRequestHandler):
    def _host_ok(self) -> bool:
        # Blocks DNS-rebinding: only accept requests addressed to localhost.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _query(self) -> tuple[str, dict]:
        url = urllib.parse.urlsplit(self.path)
        return url.path, {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}

    def do_GET(self):
        if not self._host_ok():
            return self.send_error(403)
        path, query = self._query()
        if path == "/api/config":
            return self._send_json(200, {"has_file_token": read_file_token() is not None})
        if path == "/api/datasets":
            # reaction types are only needed to show a loaded dataset
            return self._send_json(200, {"datasets": [{k: v for k, v in m.items() if k != "reactions"}
                                                      for m in datasets.list_all()]})
        if path == "/api/dataset":
            try:
                ds = datasets.load(query.get("name", ""))
            except FileNotFoundError as e:
                return self._send_json(404, {"error": str(e)})
            except ValueError as e:  # bad name or broken JSON
                return self._send_json(400, {"error": str(e)})
            return self._send_json(200, {"meta": ds.meta, "posts": ds.posts})
        if path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            return self._send(200, (STATIC / name).read_bytes(), ctype)
        self.send_error(404)

    def do_DELETE(self):
        # DELETE always needs a CORS preflight, so other websites can't call this.
        if not self._host_ok():
            return self.send_error(403)
        path, query = self._query()
        if path != "/api/dataset":
            return self.send_error(404)
        try:
            deleted = datasets.delete(query.get("name", ""))
        except ValueError as e:
            return self._send_json(400, {"error": str(e)})
        if deleted:
            print(f"Deleted dataset {query['name']!r}")
        self._send_json(200, {"deleted": deleted})

    def do_POST(self):
        if not self._host_ok():
            return self.send_error(403)
        if self.path != "/api/fetch":
            return self.send_error(404)
        # Requiring JSON forces a CORS preflight, so other websites can't trigger fetches.
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.send_error(415)
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.send_error(400)

        # Streamed NDJSON response: progress messages, then one "result" (or "error") line.
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self._fetch(req)
        except DISCONNECTED:
            print("Client disconnected, fetch stopped.")
        except Exception as e:  # report unexpected errors to the page too
            traceback.print_exc()
            try:
                self._emit(type="error", message=f"{type(e).__name__}: {e}")
            except DISCONNECTED:
                pass

    def _emit(self, **msg) -> None:
        self.wfile.write(json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
        self.wfile.flush()

    def _fetch(self, req: dict) -> None:
        # Check the name before fetching, so a typo doesn't cost a whole fetch.
        try:
            name = datasets.check_name(req.get("name") or "")
            owner = parse_group(req.get("group") or "")
        except ValueError as e:
            return self._emit(type="error", message=str(e))

        token = (req.get("token") or "").strip() or read_file_token()
        if not token:
            return self._emit(type="error", message="No API token: paste one, or put it in secret/service_token")

        vk = VK(token)
        started = time.time()
        try:
            self._emit(type="status", text="Loading group info…")
            group = get_group_info(vk, owner)
            self._emit(type="status", text="Fetching posts…")
            result = fetch_all_posts(vk, owner, progress=lambda d, t: self._emit(type="progress", done=d, total=t))
        except VKError as e:
            return self._emit(type="error", message=str(e))

        posts = result["posts"]
        meta = {
            "source": req["group"].strip(),
            "owner_id": posts[0]["owner_id"] if posts else -group["id"] if group.get("id") else owner.get("owner_id"),
            "group": group,
            "fetched_at": int(time.time()),
            "fetch_seconds": round(time.time() - started),
            "wall_total": result["total"],
            "reactions": result["reactions"],
        }
        stored = datasets.save(name, meta, posts)
        print(f"Fetched {len(posts)} posts in {meta['fetch_seconds']}s -> data/{stored}/")
        self._emit(type="result", meta=datasets.load_meta(stored), posts=posts)


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets two servers share a port silently; we want a clear failure instead.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def main() -> None:
    sys.stdout.reconfigure(errors="replace")  # Windows consoles can't print every character
    ap = argparse.ArgumentParser(prog="python -m collector")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    try:
        srv = Server(("127.0.0.1", args.port), Handler)
    except OSError:
        srv = Server(("127.0.0.1", 0), Handler)  # port busy → any free port
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Memebot collector: {url}   (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
