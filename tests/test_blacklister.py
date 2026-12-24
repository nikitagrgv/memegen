"""The blacklister: finds posts by their text, by a link or by a meme, shows the banned ones, and bans or allows them."""
import contextlib
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import annotations
import blacklist
import datasets
import memes
from blacklister import app, posts
from tests.test_bake import Base, caption, entry, post
from webui import ban
from webui.server import Server

class World(Base):
    """Two datasets, and a folder for memes."""

    def setUp(self):
        super().setUp()
        out = Path(self.tmp.name) / "output"
        out.mkdir()
        for p in (mock.patch.object(memes, "OUTPUT", out), mock.patch.object(posts, "_index", None),
                  mock.patch.object(posts, "_read_before", {}), contextlib.redirect_stdout(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.dataset("one", [(post(1), self.entry(1, "Когда всё\nсломалось")), (post(2), self.entry(2, "Сломалось, когда уже всё")),
                             (post(3), self.entry(3, "Ёжик в тумане")), (post(4), {"error": "404", "kind": "not_found"}), (post(5), None)])
        self.dataset("two", [(post(1, owner=-2), self.entry(6, "КОГДА ВСЕ СЛОМАЛОСЬ!", "vk.com/two")),
                             (post(2, owner=-2), self.entry(7, "Когда блоков много", *["и ещё один"] * 5))], owner=-2)

    @staticmethod
    def entry(n, *texts):
        return {**entry(*[caption(100 + 90 * i, t) for i, t in enumerate(texts)]), "url": f"https://vk/{n}.jpg"}

    def found(self, q="", *args, **kwargs):
        return [p["key"] for p in app.find(q, *args, **kwargs)["posts"]]

    def meme(self, base, *donors, end=""):
        name = f"20261220-101500-{base}{end}"
        (memes.OUTPUT / f"{name}.jpg").write_bytes(b"jpg")
        (memes.OUTPUT / f"{name}.json").write_text(json.dumps({"base": {"key": base}, "donors": [{"key": d} for d in donors]}), "utf-8")
        return f"{name}.jpg"


class Finding(World):
    def test_banned_as_a_base_then_as_a_donor_too(self):
        blacklist.add("-1_3", "base")
        blacklist.add("-1_1", "base")
        blacklist.add("-2_1", "donor")
        self.assertEqual(self.found(), ["-1_1", "-1_3", "-2_1"], "the last ones first")
        self.assertEqual(self.found(show="base"), ["-1_1", "-1_3"])
        self.assertEqual(self.found("ежик", "base"), ["-1_3"])
        self.assertEqual(self.found("ежик", "donor"), [])
        self.assertEqual(ban.ban({"post": "-1_3", "role": "donor", "banned": True}),
                         {"banned": {"base": ["-1_3", "-1_1"], "donor": ["-2_1", "-1_3"]}})
        self.assertEqual(self.found("ежик", "donor"), ["-1_3"])
        self.assertEqual(self.found(), ["-1_1", "-1_3", "-2_1"], "one that's on both lists is shown once")
        ban.ban({"post": "-1_3", "role": "base", "banned": False})
        self.assertEqual((blacklist.load("base"), blacklist.load("donor")), (["-1_1"], ["-2_1", "-1_3"]))

    def test_all_the_banned_are_given_at_once(self):
        for i in range(1, 100):
            blacklist.add(f"-9_{i}", "base")
        self.assertEqual(len(self.found(count=5, skip=5)), 99)

    def test_by_text(self):
        self.assertEqual(self.found("когда все сломалось", "all"), ["-1_1", "-2_1", "-1_2"], "those with the very phrase first")
        self.assertEqual(self.found("тумане ёж", "all"), ["-1_3"])
        self.assertEqual(self.found("блоков", "all"), [], "no memes are made of it anyway")
        self.assertEqual(self.found("?!", "all"), [])
        self.assertEqual(set(self.found("", "all")), {"-1_1", "-1_2", "-1_3", "-2_1"})
        page = app.find("когда", "all", skip=1, count=1)
        self.assertEqual((len(page["posts"]), page["total"]), (1, 3))
        with self.assertRaises(ValueError):
            app.find("", "both")

    def test_by_link(self):
        for q in ("https://vk.com/wall-1_3", "-1_3", " https://vk.com/some_group?w=wall-1_3%2Fall "):
            self.assertEqual(self.found(q), ["-1_3"], "banned or not")
        p, = app.find("-2_2")["posts"]
        self.assertEqual((p["src"], p["ds"]), ("https://vk/7.jpg", "two"))
        self.assertIn("6 text blocks", p["problem"])
        for key, ds in (("-1_4", "one"), ("-1_5", None), ("-77_1", None)):  # failed, not annotated, not in the datasets
            with self.subTest(key=key):
                p, = app.find(key)["posts"]
                self.assertEqual((p["key"], p["src"], p["ds"]), (key, None, ds))

    def test_by_meme(self):
        file = self.meme("-1_1", "-2_1", "-1_3", "-2_1")
        for q in (file, f"http://localhost:10889/output/{file}", f"output\\{file[:-4]}.json"):
            with self.subTest(q=q):
                r = app.find(q)
                self.assertEqual(r["meme"], {"file": file, "url": f"/output/{file}"})
                self.assertEqual([(p["key"], p["used"]) for p in r["posts"]],
                                 [("-1_1", ["base"]), ("-2_1", ["donor 1", "donor 3"]), ("-1_3", ["donor 2"])])
        self.assertEqual(self.found(self.meme("-1_1", "-1_2", end="~2")), ["-1_1", "-1_2"], "another one of the same second")
        (memes.OUTPUT / file).with_suffix(".json").unlink()
        r = app.find(file)
        self.assertNotIn("meme", r)
        self.assertEqual([p["key"] for p in r["posts"]], ["-1_1"], "without the recipe the base is known still, by the name")

    def test_memes_made_of_banned_posts(self):
        both, base, donor, fine = (self.meme(*keys, end=f"~{n}") for n, keys in enumerate(
            [("-1_1", "-1_3", "-1_1"), ("-1_1", "-1_2"), ("-1_2", "-2_1", "-1_3"), ("-1_2", "-1_1")], 2))
        self.assertEqual(memes.made_of_banned(), [])
        blacklist.add("-1_1", "base")
        blacklist.add("-1_3", "donor")
        self.assertEqual({m["file"]: m["banned"] for m in memes.made_of_banned()},
                         {both: ["base", "donor 1"], base: ["base"], donor: ["donor 2"]}, "-1_1 is fine as a donor")
        (memes.OUTPUT / base).with_suffix(".json").unlink()
        self.assertIn({"file": base, "banned": ["base"]}, memes.made_of_banned(), "known by the name")

        r = app.delete_made([both, fine, "../data/base_blacklist.txt"])
        self.assertEqual((r["deleted"], r["failed"], {m["file"] for m in r["memes"]}), (1, 0, {base, donor}))
        left = {p.name for p in memes.OUTPUT.iterdir()}
        self.assertEqual(left, {base, donor, donor.replace(".jpg", ".json"), fine, fine.replace(".jpg", ".json")}, "the recipe too")
        self.assertEqual(blacklist.load("base"), ["-1_1"])
        blacklist.remove("-1_3", "donor")  # allowed again while the page still shows its meme
        self.assertEqual(app.delete_made([donor])["deleted"], 0)
        with mock.patch.object(memes, "delete", side_effect=PermissionError):
            r = app.delete_made([base])
        self.assertEqual((r["deleted"], r["failed"], [m["file"] for m in r["memes"]]), (0, 1, [base]))
        for bad in (None, "all", [1]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                app.delete_made(bad)

    def test_same_text(self):
        self.assertEqual([p["same"] for p in app.find("", "all")["posts"]], [1, 0, 0, 1])
        self.assertEqual([p["key"] for p in posts.load().same("-1_1")], ["-2_1"])
        self.assertEqual(posts.load().same("-77_1"), [])

    def test_the_datasets_are_read_again_once_they_change(self):
        index = posts.load()
        self.assertIs(posts.load(), index)
        entries = annotations.load("two")
        entries["-2_9"] = self.entry(9, "Совсем новый текст")
        annotations.save("two", entries, {})
        self.assertEqual(self.found("совсем новый", "all"), ["-2_9"])
        self.assertIs(posts.load().sets[0], index.sets[0], "the other one isn't")
        datasets.delete("two")
        self.assertEqual(self.found("совсем новый", "all"), [])


class Pages(World):
    """The same through the server, as the page does it."""

    def setUp(self):
        super().setUp()
        srv = Server(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_address[1]}"

    def ask(self, path, body=None):
        req = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def test_requests(self):
        for path in ("/", "/app.js", "/style.css", "/base.js"):
            self.assertEqual(self.ask(path)[0], 200, path)
        code, body = self.ask("/api/ban", {"post": "-1_3", "role": "donor", "banned": True})
        self.assertEqual((code, json.loads(body)), (200, {"banned": {"base": [], "donor": ["-1_3"]}}))
        self.assertEqual(json.loads(self.ask("/api/banned")[1]), {"banned": {"base": [], "donor": ["-1_3"]}})
        r = json.loads(self.ask("/api/posts?q=&show=banned&skip=0&count=48")[1])
        self.assertEqual([(p["key"], p["texts"], p["src"]) for p in r["posts"]], [("-1_3", ["Ёжик в тумане"], "https://vk/3.jpg")])
        self.assertEqual([p["key"] for p in json.loads(self.ask("/api/same?post=-1_1")[1])["posts"]], ["-2_1"])
        file = self.meme("-1_1", "-2_1")
        self.assertEqual(json.loads(self.ask("/api/memes?skip=0&count=60")[1]), {"files": [file], "total": 1})
        self.assertEqual(self.ask(f"/output/{file}"), (200, b"jpg"))
        self.assertEqual(json.loads(self.ask("/api/made")[1]), {"memes": []}, "-1_3 isn't in it")
        self.ask("/api/ban", {"post": "-2_1", "role": "donor", "banned": True})
        self.assertEqual(json.loads(self.ask("/api/made")[1]), {"memes": [{"file": file, "banned": ["donor 1"]}]})
        self.assertEqual(json.loads(self.ask("/api/delete_made", {"files": [file]})[1]), {"deleted": 1, "failed": 0, "memes": []})
        self.assertEqual(self.ask(f"/output/{file}")[0], 404)

    def test_bad_requests(self):
        for body in ({}, {"post": "-1_3", "role": "both", "banned": True}, {"post": "nope", "role": "base", "banned": True},
                     {"post": "-1_3", "role": "base", "banned": "yes"}, {"post": "-1_3", "role": ["base"], "banned": True}):
            with self.subTest(body=body):
                self.assertEqual(self.ask("/api/ban", body)[0], 400)
        self.assertEqual(self.ask("/api/posts?show=nope")[0], 400)
        self.assertEqual(self.ask("/api/delete_made", {})[0], 400)
        self.assertEqual(self.ask("/api/same?post=nope")[0], 400)
        self.assertEqual(self.ask("/output/..%2Fdata%2Fsettings.json")[0], 404)
        (datasets.DATA_DIR / blacklist.FILES["donor"]).write_text("oops\n", "utf-8")
        code, body = self.ask("/api/posts")
        self.assertEqual(code, 400)
        self.assertIn("donor_blacklist.txt, line 1", json.loads(body)["error"])


if __name__ == "__main__":
    unittest.main()
