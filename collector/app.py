"""Collector: a local web UI that fetches VK group walls into datasets and lets you browse them.

Run from the project root:
    python -m collector                     → serves http://127.0.0.1:8765 and opens it in the browser
    python -m collector --port 9000 --no-browser

Datasets are saved to data/<name>/ (see datasets.py), where other scripts read them.
The API token stays in this process: the page only sends an optional override,
and the default token is read from secret/service_token on the server side.
"""
import time
from pathlib import Path

import datasets
from vk_client import VK, VKError, fetch_all_posts, get_group_info, parse_group, read_file_token
from webui.server import AppHandler, serve


class Handler(AppHandler):
    static_dir = Path(__file__).parent / "static"

    def get(self, path, query):
        if path == "/api/config":
            return self.send_json(200, {"has_file_token": read_file_token() is not None})
        if path == "/api/dataset":
            try:
                ds = datasets.load(query.get("name", ""))
            except FileNotFoundError as e:
                return self.send_json(404, {"error": str(e)})
            except ValueError as e:  # bad name or broken JSON
                return self.send_json(400, {"error": str(e)})
            return self.send_json(200, {"meta": ds.meta, "posts": ds.posts})
        return False

    def delete(self, path, query):
        if path != "/api/dataset":
            return False
        try:
            deleted = datasets.delete(query.get("name", ""))
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        if deleted:
            print(f"Deleted dataset {query['name']!r}")
        return self.send_json(200, {"deleted": deleted})

    def post(self, path, body):
        if path == "/api/fetch":
            return self.stream(self._fetch, body)
        return False

    def _fetch(self, req: dict) -> None:
        # Check everything before fetching, so a typo doesn't cost a whole fetch.
        try:
            name = datasets.check_name(req.get("name") or "")
            owner = parse_group(req.get("group") or "")
            since, until = (_unix_time(req.get(k)) for k in ("since", "until"))
        except ValueError as e:
            return self.emit(type="error", message=str(e))
        if since is not None and until is not None and since >= until:
            return self.emit(type="error", message="The period starts after it ends")

        token = (req.get("token") or "").strip() or read_file_token()
        if not token:
            return self.emit(type="error", message="No API token: paste one, or put it in secret/service_token")

        vk = VK(token)
        started = time.time()
        try:
            self.emit(type="status", text="Loading group info…")
            group = get_group_info(vk, owner)
            self.emit(type="status", text="Fetching posts…")
            result = fetch_all_posts(vk, owner, since=since, until=until,
                                     progress=lambda d, t: self.emit(type="progress", done=d, total=t),
                                     status=lambda text: self.emit(type="status", text=text))
        except VKError as e:
            return self.emit(type="error", message=str(e))

        posts = result["posts"]
        meta = {
            "source": req["group"].strip(),
            "owner_id": posts[0]["owner_id"] if posts else -group["id"] if group.get("id") else owner.get("owner_id"),
            "group": group,
            "fetched_at": int(time.time()),
            "fetch_seconds": round(time.time() - started),
            "period": {"since": since, "until": until},
            "wall_total": result["total"],
            "reactions": result["reactions"],
        }
        stored = datasets.save(name, meta, posts)
        print(f"Fetched {len(posts)} posts in {meta['fetch_seconds']}s -> data/{stored}/")
        self.emit(type="result", meta=datasets.load_meta(stored), posts=posts)


def _unix_time(v) -> int | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"Bad time in the period: {v!r}")
    return int(v)


def main() -> None:
    serve(Handler, "Memebot collector", 8765)


if __name__ == "__main__":
    main()
