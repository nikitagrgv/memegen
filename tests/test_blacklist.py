"""Blacklisted posts are never a meme's base, but still donors (blacklist.py)."""
import random

import bake
import blacklist
import datasets
from tests.test_bake import Base, caption, entry, post


class Blacklist(Base):
    def write(self, text):
        datasets.DATA_DIR.mkdir(exist_ok=True)
        (datasets.DATA_DIR / blacklist.FILE).write_text(text, "utf-8")

    def test_ways_to_write_a_post(self):
        for text, key in {
            "-1_23": "-1_23", "1_23": "1_23", " -1_23\n": "-1_23",
            "https://vk.com/wall-1_23": "-1_23", "https://vk.ru/wall1_23?reply=5": "1_23",
            "https://vk.com/some_group?w=wall-1_23%2Fall": "-1_23",
            "20261220-224209--1_23.jpg": "-1_23", "20261220-224209-1_23.jpg": "1_23",
            "http://localhost:10889/output/20261220-224209--1_23.jpg": "-1_23",
            "output\\20261220-224209--1_23~2.json": "-1_23",
        }.items():
            with self.subTest(text=text):
                self.assertEqual(blacklist.post_key(text), key)
        for bad in ("", "nope", "1", "https://vk.com/some_group", "20261220-224209", "x1_23"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                blacklist.post_key(bad)

    def test_add(self):
        self.assertEqual(blacklist.load(), set(), "no file yet")
        self.assertEqual(blacklist.add("-1_23"), ("-1_23", True))
        self.assertEqual(blacklist.add("https://vk.com/wall-1_23"), ("-1_23", False))
        self.write("# no good\n-1_23  # a comment\n\nhttps://vk.com/wall-1_5")  # by hand, no newline at the end
        blacklist.add("2_7")
        self.assertEqual(blacklist.load(), {"-1_23", "-1_5", "2_7"})
        self.assertIn("# a comment", (datasets.DATA_DIR / blacklist.FILE).read_text("utf-8"), "what was there stays")

    def test_a_bad_line_is_told(self):
        self.write("-1_23\noops\n")
        with self.assertRaisesRegex(ValueError, "line 2: .*oops"):
            blacklist.load()

    def test_never_the_base_still_a_donor(self):
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"))) for i in range(1, 4)])
        b = bake.Bake(bake.bake(["ds"])["path"])
        for key in ("-1_2", "-1_99"):  # the other one isn't in the bake
            blacklist.add(key)
        banned = blacklist.numbers(b)
        self.assertEqual(banned, {b.find(-1, 2)})
        memes = [b.random_meme(random.Random(seed), not_base=banned) for seed in range(60)]
        self.assertEqual({base for base, _ in memes}, set(range(3)) - banned)
        self.assertTrue(banned <= {p for _, donors in memes for p, _ in donors})
        with self.assertRaises(ValueError):
            b.random_meme(not_base=range(3))
