"""The combinator makes memes from a bake: images downloaded (or a kept local copy), the meme and its recipe saved."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import annotations
import bake
import blacklist
import datasets
import imgutil
import memes
import settings
from combinator import app
from tests.test_bake import caption, entry, post


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old = datasets.DATA_DIR, bake.DIR, settings.FILE, memes.OUTPUT, imgutil.download
        datasets.DATA_DIR, bake.DIR, settings.FILE, memes.OUTPUT = root / "data", root / "baked", root / "s.json", root / "out"
        imgutil.download = self.download
        self.downloads = []
        memes._cache.clear()
        bake._open.clear()

    def tearDown(self):
        datasets.DATA_DIR, bake.DIR, settings.FILE, memes.OUTPUT, imgutil.download = self.old
        self.tmp.cleanup()

    def download(self, url):
        self.downloads.append(url)
        return cv2.imencode(".png", np.full((800, 1000, 3), 200, np.uint8))[1].tobytes()


class PostImage(Base):
    def test_downloaded_and_cached(self):
        e = {"dataset": "ds", "url": "https://vk/1.jpg", "w": 1000, "h": 800}
        memes.post_image(e)
        memes.post_image(e)
        self.assertEqual(self.downloads, ["https://vk/1.jpg"])

    def test_scaled_to_the_size_the_boxes_are_for(self):
        img = memes.post_image({"dataset": "ds", "url": "https://vk/1.jpg", "w": 160, "h": 120})
        self.assertEqual(img.shape, (120, 160, 3))

    def test_local_copy_first(self):
        datasets.save("ds", {}, [])
        (datasets.folder("ds") / "images").mkdir()
        imgutil.write_bytes(datasets.folder("ds") / "images" / "-1_1.png", self.download("x"))
        img = memes.post_image({"dataset": "ds", "image": "images/-1_1.png", "url": "https://vk/1.jpg", "w": 1000, "h": 800})
        self.assertEqual(img.shape, (800, 1000, 3))
        self.assertEqual(self.downloads, ["x"], "nothing downloaded")


class Create(Base):
    def test_meme_and_recipe(self):
        items = [(post(1), entry(caption(100, "Первый текст"), caption(500, "Второй текст"))),
                 (post(2), entry(caption(300, "Третий текст"))), (post(3), entry(caption(600, "Четвёртый текст")))]
        datasets.save("ds", {"owner_id": -1}, [p for p, _ in items])
        annotations.save("ds", {annotations.key(p): e for p, e in items}, {})
        key = bake.bake(["ds"])["key"]
        r = app.create({"bake": key, "base": 0, "blocks": [0, 1], "donors": [{"post": 1, "block": 0}, {"post": 2, "block": 0}],
                        "margin": {"margin_px": 5}})
        self.assertTrue((memes.OUTPUT / r["file"]).is_file())
        recipe = json.loads((memes.OUTPUT / r["file"]).with_suffix(".json").read_text("utf-8"))
        self.assertEqual((recipe["bake"], recipe["donor_bake"]), (key, key))
        self.assertEqual(recipe["base"], {"post": 0, "dataset": "ds", "key": "-1_1", "blocks": [0, 1]})
        self.assertEqual([d["key"] for d in recipe["donors"]], ["-1_2", "-1_3"])
        self.assertEqual(recipe["margin"], {"margin_px": 5, "margin_image": 0, "margin_block": 0})
        self.assertEqual(sorted(self.downloads), ["https://vk/1.jpg", "https://vk/2.jpg", "https://vk/3.jpg"])
        for bad in ({"base": 5}, {"blocks": [0, 2]}, {"blocks": [0, 0]}, {"donors": [{"post": 1, "block": 0}]}, {"margin": {"margin_px": -1}}):
            with self.subTest(bad=bad), self.assertRaises((ValueError, IndexError)):
                app.create({"bake": key, "base": 0, "blocks": [0, 1],
                            "donors": [{"post": 1, "block": 0}, {"post": 2, "block": 0}], **bad})

    def test_donors_of_another_bake(self):
        items = [(post(1), entry(caption(100, "Первый текст"))), (post(2), entry(caption(300, "Второй текст"), caption(500, "Третий текст")))]
        datasets.save("ds", {"owner_id": -1}, [p for p, _ in items])
        annotations.save("ds", {annotations.key(p): e for p, e in items}, {})
        one, two = (bake.load(bake.bake(["ds"], o)["key"]) for o in ({"max_blocks": 1}, {"min_blocks": 2}))
        recipe = memes.create(one, 0, [0], [(0, 1)], donors_from=two)["recipe"]
        self.assertEqual((recipe["bake"], recipe["donor_bake"]), (one.key, two.key))
        self.assertEqual((recipe["base"]["key"], recipe["donors"][0]["key"]), ("-1_1", "-1_2"))
        with self.assertRaises(ValueError):
            memes.create(one, 0, [0], [(0, 1)])  # the first bake's post has one block


    def test_blacklisted_posts(self):
        items = [(post(i), entry(caption(100, f"Текст номер {i}"))) for i in (1, 2)]
        datasets.save("ds", {"owner_id": -1}, [p for p, _ in items])
        annotations.save("ds", {annotations.key(p): e for p, e in items}, {})
        b = bake.load(bake.bake(["ds"])["key"])
        blacklist.add("-1_1", "base")
        with self.assertRaisesRegex(ValueError, "-1_1 is blacklisted as a base"):
            memes.create(b, 0, [0], [(1, 0)])
        self.assertEqual(self.downloads, [])
        self.assertEqual(memes.create(b, 1, [0], [(0, 0)])["recipe"]["donors"][0]["key"], "-1_1", "fine as a donor")
        sent = []
        app.Handler._pool(mock.Mock(send_json=lambda code, body: sent.append(body)), b.key)
        self.assertEqual([(p["no_base"], p["no_donor"]) for p in sent[0]["posts"]], [(True, False), (False, False)])
        blacklist.add("-1_1", "donor")
        with self.assertRaisesRegex(ValueError, "-1_1 is blacklisted as a donor"):
            memes.create(b, 1, [0], [(0, 0)])
        app.Handler._pool(mock.Mock(send_json=lambda code, body: sent.append(body)), b.key)
        self.assertEqual([(p["no_base"], p["no_donor"]) for p in sent[1]["posts"]], [(True, True), (False, False)])


if __name__ == "__main__":
    unittest.main()
