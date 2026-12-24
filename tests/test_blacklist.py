"""Posts blacklisted as a meme's base, as a donor, or as both (blacklist.py)."""
import contextlib
import io
import random
from unittest import mock

import bake
import blacklist
import datasets
from tests.test_bake import Base, caption, entry, post


class Blacklist(Base):
    def write(self, text, role="base"):
        datasets.DATA_DIR.mkdir(exist_ok=True)
        (datasets.DATA_DIR / blacklist.FILES[role]).write_text(text, "utf-8")

    def read(self, role="base"):
        return (datasets.DATA_DIR / blacklist.FILES[role]).read_text("utf-8")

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
        self.assertEqual(blacklist.load("base"), [], "no file yet")
        self.assertEqual(blacklist.add("-1_23", "base"), ("-1_23", True))
        self.assertEqual(blacklist.add("https://vk.com/wall-1_23", "base"), ("-1_23", False))
        self.write("# no good\n-1_23  # a comment\n\nhttps://vk.com/wall-1_5")  # by hand, no newline at the end
        blacklist.add("2_7", "base")
        self.assertEqual(blacklist.load("base"), ["-1_23", "-1_5", "2_7"])
        self.assertIn("# a comment", self.read(), "what was there stays")

    def test_two_lists(self):
        blacklist.add("-1_1", "base")
        blacklist.add("-1_2", "donor")
        self.assertEqual((blacklist.load("base"), blacklist.load("donor")), (["-1_1"], ["-1_2"]))
        self.assertEqual(blacklist.add("-1_1", "donor"), ("-1_1", True), "banned as a base, now as a donor too")
        self.assertEqual(blacklist.remove("-1_1", "base"), ("-1_1", True))
        self.assertEqual((blacklist.load("base"), blacklist.load("donor")), ([], ["-1_2", "-1_1"]))
        for f in (blacklist.add, blacklist.remove):
            with self.assertRaises(ValueError):
                f("-1_1", "both")

    def test_remove(self):
        self.assertEqual(blacklist.remove("-1_23", "base"), ("-1_23", False), "no file yet")
        self.assertFalse((datasets.DATA_DIR / blacklist.FILES["base"]).exists())
        self.write("# mine\n-1_23  # bad\n-1_234\n\nhttps://vk.com/wall-1_23\n2_7")
        self.assertEqual(blacklist.remove("https://vk.com/wall-1_23", "base"), ("-1_23", True), "however it's written")
        self.assertEqual(self.read(), "# mine\n-1_234\n\n2_7\n")
        self.assertEqual(blacklist.remove("-1_23", "base"), ("-1_23", False))

    def test_command_line(self):
        def run(*args):
            with mock.patch("sys.argv", ["blacklist.py", *args]), contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), "utf-8")) as out:
                blacklist.main()
                out.flush()
                return out.buffer.getvalue().decode().split("\n")
        self.assertIn("Banned as a base", run("-1_23")[0])
        self.assertIn("Already banned", run("wall-1_23")[0])
        self.assertIn("Banned as a donor", run("--donor", "-1_5")[0])
        self.assertEqual([s.strip() for s in run()], ["Never a base:", "https://vk.com/wall-1_23", "Never a donor:", "https://vk.com/wall-1_5", ""])
        self.assertIn("Allowed again as a donor", run("--remove", "--donor", "wall-1_5")[0])
        self.assertEqual((blacklist.load("base"), blacklist.load("donor")), (["-1_23"], []))

    def test_a_bad_line_is_told(self):
        self.write("-1_23\noops\n")
        with self.assertRaisesRegex(ValueError, "line 2: .*oops"):
            blacklist.load("base")
        for f in (blacklist.add, blacklist.remove):
            with self.assertRaisesRegex(ValueError, "line 2"):
                f("-1_23", "base")
        self.assertEqual(self.read(), "-1_23\noops\n", "left for the one who wrote it to mend")

    def test_never_the_base_still_a_donor(self):
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"))) for i in range(1, 4)])
        b = bake.Bake(bake.bake(["ds"])["path"])
        for key in ("-1_2", "-1_99"):  # the other one isn't in the bake
            blacklist.add(key, "base")
        banned = blacklist.numbers(b, "base")
        self.assertEqual(banned, {b.find(-1, 2)})
        memes = [b.random_meme(random.Random(seed), not_base=banned) for seed in range(60)]
        self.assertEqual({base for base, _ in memes}, set(range(3)) - banned)
        self.assertTrue(banned <= {p for _, donors in memes for p, _ in donors})
        with self.assertRaises(ValueError):
            b.random_meme(not_base=range(3))

    def test_never_a_donor_still_the_base(self):
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"))) for i in range(1, 4)])
        b = bake.Bake(bake.bake(["ds"])["path"])
        blacklist.add("-1_2", "donor")
        banned = blacklist.numbers(b, "donor")
        memes = [b.random_meme(random.Random(seed), not_donors=banned) for seed in range(60)]
        self.assertEqual({base for base, _ in memes}, set(range(3)))
        self.assertEqual({p for _, donors in memes for p, _ in donors}, set(range(3)) - banned)
        one = [b.random_meme(random.Random(seed), not_donors={0, 1}) for seed in range(20)]
        self.assertEqual({p for _, donors in one for p, _ in donors}, {2}, "its own text rather than a banned one")
        with self.assertRaisesRegex(ValueError, "as a donor"):
            b.random_meme(not_donors=range(3))
