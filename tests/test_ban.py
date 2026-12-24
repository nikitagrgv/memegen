"""Banning the posts of a meme from the apps that make memes (webui/ban.py)."""
import contextlib
import io
import json
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import annotations
import bake
import blacklist
import combinator.app
import datasets
import memes
import poster.app
import shorts.app
from poster import process
from tests.test_bake import Base, caption, entry, post
from webui import ban
from webui.server import Server


class World(Base):
    def setUp(self):
        super().setUp()
        out = Path(self.tmp.name) / "output"
        out.mkdir()
        for p in (mock.patch.object(memes, "OUTPUT", out), contextlib.redirect_stdout(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.dataset("ds", [(post(i), {**entry(caption(100, f"Текст номер {i}"), caption(400, f"Ещё текст {i}")), "url": f"https://vk/{i}.jpg"})
                            for i in range(1, 5)])
        self.bake = bake.load(bake.bake(["ds"])["key"])

    def meme(self, base, *donors, name="20261220-101500", **recipe):
        """base: a post's number; donors: (post, block)"""
        part = lambda n, **more: {"post": self.bake.find(-1, n), "dataset": "ds", "key": f"-1_{n}", **more}
        file = f"{name}--1_{base}.jpg"
        (memes.OUTPUT / file).write_bytes(b"jpg")
        (memes.OUTPUT / file).with_suffix(".json").write_text(json.dumps(
            {"bake": self.bake.key, "base": part(base, blocks=[0, 1]), "donors": [part(n, block=j) for n, j in donors], **recipe}), "utf-8")
        return file


class PostsOf(World):
    def test_with_the_texts_that_were_used(self):
        first, second = [100, 100, 900, 180], [100, 400, 900, 480]
        for more in ({}, {"donor_bake": self.bake.key}):  # older recipes have no donor_bake: it's the same one
            base, donor = ban.posts_of(self.meme(1, (3, 1), (3, 0), **more))
            self.assertEqual((base["key"], base["used"], base["boxes"], base["src"], base["ds"]), ("-1_1", ["base"], [first, second], "https://vk/1.jpg", "ds"))
            self.assertEqual((donor["key"], donor["used"], donor["boxes"]), ("-1_3", ["donor 1", "donor 2"], [second, first]))
            self.assertEqual((donor["w"], donor["h"], donor["owner_id"], donor["id"]), (1000, 800, -1, 3))

    def test_when_things_are_gone(self):
        file = self.meme(1, (3, 1))
        other = self.meme(2, (4, 0), name="20261220-101501", bake="0" * 16)
        self.assertEqual([(p["src"], p["boxes"]) for p in ban.posts_of(other)], [("https://vk/2.jpg", []), ("https://vk/4.jpg", [])], "from the dataset")
        bake.delete(self.bake.key)
        self.assertEqual([p["src"] for p in ban.posts_of(file)], ["https://vk/1.jpg", "https://vk/3.jpg"])
        annotations.save("ds", {"-1_1": {"error": "404", "kind": "not_found"}}, {})
        self.assertEqual([(p["key"], p["src"]) for p in ban.posts_of(file)], [("-1_1", None), ("-1_3", None)])
        datasets.delete("ds")
        self.assertEqual([(p["key"], p["src"]) for p in ban.posts_of(file)], [("-1_1", None), ("-1_3", None)])
        (memes.OUTPUT / file).with_suffix(".json").unlink()
        self.assertEqual([(p["key"], p["used"]) for p in ban.posts_of(file)], [("-1_1", ["base"])], "by the name")
        for bad in ("", "nope.jpg", "../data/settings.json", file.replace(".jpg", ".json")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ban.posts_of(bad)

    def test_a_meme_named_by_hand_is_no_trouble(self):
        (memes.OUTPUT / "20261220-101500-mine.jpg").write_bytes(b"jpg")
        file = self.meme(1, (3, 1))
        blacklist.add("-1_1", "base")
        self.assertEqual(memes.made_of_banned(), [{"file": file, "banned": ["base"]}])


class Apps(World):
    def ask(self, url, body=None):
        req = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_every_app_that_makes_memes(self):
        files = [self.meme(1, (3, 1)), self.meme(2, (1, 0), name="20261220-101501"), self.meme(4, (3, 0), name="20261220-101502")]
        for app in (combinator.app, poster.app, shorts.app):
            with self.subTest(app=app.__name__), Server(("127.0.0.1", 0), app.Handler) as srv:
                threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
                url = f"http://127.0.0.1:{srv.server_address[1]}"
                code, r = self.ask(f"{url}/api/made_of?meme={files[0]}")
                self.assertEqual((code, [p["key"] for p in r["posts"]], r["banned"]), (200, ["-1_1", "-1_3"], {"base": [], "donor": []}))
                self.assertEqual(self.ask(f"{url}/api/ban", {"post": "-1_3", "role": "donor", "banned": True}), (200, {"banned": {"base": [], "donor": ["-1_3"]}}))
                self.assertEqual(self.ask(f"{url}/api/made_of_banned", {"files": files[:2]}), (200, {"memes": [{"file": files[0], "banned": ["donor 1"]}]}))
                self.assertEqual(self.ask(f"{url}/api/ban", {"post": "-1_3", "role": "donor", "banned": False})[0], 200)
                self.assertEqual(self.ask(f"{url}/api/banned"), (200, {"banned": {"base": [], "donor": []}}))
                for path, body in (("/api/made_of?meme=nope", None), ("/api/ban", {"post": "-1_3"}), ("/api/made_of_banned", {"files": "all"})):
                    self.assertEqual(self.ask(url + path, body)[0], 400, path)
                srv.shutdown()

    def test_banned_while_memes_are_being_made(self):
        used = []

        def create(b, base, blocks, donors, margin, pool):
            used.append((b.entry(base)["key"], {pool.entry(p)["key"] for p, _ in donors}))
            if len(used) == 1:
                for i in (1, 2, 3):
                    blacklist.add(f"-1_{i}", "base")
                    blacklist.add(f"-1_{i + 1}", "donor")
            return {"file": "x.jpg", "recipe": {"base": {"key": "-1_1"}, "donors": []}}

        with mock.patch.object(memes, "create", create):
            process.make(["ds"], None, None, None, 6)
        self.assertEqual(used[1:], [("-1_4", {"-1_1"})] * 5)

    def test_the_collector_needs_only_the_standard_library(self):
        code = "import sys, collector.app; sys.exit(bool({'numpy', 'cv2'} & set(sys.modules)))"
        self.assertEqual(subprocess.run([sys.executable, "-c", code], cwd=Path(ban.__file__).parent.parent, timeout=30).returncode, 0)


if __name__ == "__main__":
    unittest.main()
