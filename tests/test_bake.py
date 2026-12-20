"""Baking posts into one file and reading it back (bake.py), in a temporary data folder."""
import json
import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import annotations
import bake
import datasets
import settings
import watermark

GOOD = "Когда наконец всё работает"


def line(box, text=GOOD):
    return {"box": box, "text": text, "score": 0.9}


def post(n, likes=10, owner=-1):
    return {"id": n, "owner_id": owner, "date": 1_700_000_000 + n, "likes": likes,
            "atts": [{"t": "photo", "full": f"https://vk/{n}.jpg"}]}


def entry(*blocks, w=1000, h=800):
    """blocks: (box, text, [line boxes]); a line per box if none given."""
    lines, out = [], []
    for box, text, line_boxes in blocks:
        ids = []
        for lb in line_boxes or [box]:
            ids.append(len(lines))
            lines.append(line(lb, text))
        out.append({"box": box, "lines": ids, "text": text, "score": 0.9})
    return {"url": None, "w": w, "h": h, "lines": lines, "blocks": out}


def caption(y, text=GOOD, x0=100, x1=900, lines=None):
    return [x0, y, x1, y + 80], text, lines


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old = datasets.DATA_DIR, bake.DIR, settings.FILE
        datasets.DATA_DIR, bake.DIR, settings.FILE = root / "data", root / "baked", root / "settings.json"
        bake._digests.clear()
        bake._open.clear()

    def tearDown(self):
        datasets.DATA_DIR, bake.DIR, settings.FILE = self.old
        self.tmp.cleanup()

    def dataset(self, name, items, owner=-1):
        """items: [(post, entry or None)]"""
        datasets.save(name, {"owner_id": owner, "group": {"name": name.upper()}}, [p for p, _ in items])
        annotations.save(name, {annotations.key(p): e for p, e in items if e}, {})


class Baking(Base):
    def setUp(self):
        super().setUp()
        e1 = entry(caption(20, "Верхний текст", lines=[[100, 20, 900, 60], [150, 60, 850, 100]]), caption(600))
        e1["url"] = "https://vk/1-full.jpg"
        e1["blocks"].insert(1, {"box": [400, 300, 420, 310], "lines": [], "text": "#", "score": 0.3})  # junk
        self.dataset("one", [(post(1), e1), (post(2), entry(caption(500, "Другой текст тут"))),
                             (post(3), None), (post(4), {"error": "404", "kind": "not_found"})])

    def test_round_trip(self):
        info = bake.bake(["one"])
        self.assertFalse(info["cached"])
        self.assertEqual((info["posts"], info["blocks"], info["usable"]), (2, 3, 2))
        self.assertEqual(info["datasets"], [{"name": "one", "owner_id": -1, "group": "ONE", "usable": 2, "baked": 2}])
        b = bake.Bake(info["path"])
        self.assertEqual(len(b), 2)
        e = b.entry(0)
        self.assertEqual({k: e[k] for k in ("owner_id", "id", "key", "dataset", "url", "w", "h")},
                         {"owner_id": -1, "id": 1, "key": "-1_1", "dataset": "one", "url": "https://vk/1-full.jpg",
                          "w": 1000, "h": 800})
        # the junk block is gone; the blocks are renumbered, their lines too
        self.assertEqual(e["blocks"], [{"box": [100, 20, 900, 100], "lines": [0, 1]}, {"box": [100, 600, 900, 680], "lines": [2]}])
        self.assertEqual([ln["box"] for ln in e["lines"]], [[100, 20, 900, 60], [150, 60, 850, 100], [100, 600, 900, 680]])
        self.assertNotIn("text", e["blocks"][0], "no debug data")
        self.assertEqual(b.entry(1)["url"], "https://vk/2.jpg", "an entry without url: the post's photo")
        self.assertEqual(b.entries(), [b.entry(0), b.entry(1)])
        self.assertEqual([b.block_count(i) for i in range(2)], [2, 1])
        self.assertEqual(b.sizes.tolist(), [[800, 80], [800, 80], [800, 80]])

    def test_debug_data(self):
        b = bake.Bake(bake.bake(["one"], {"debug": True})["path"])
        e = b.entry(0)
        self.assertEqual([(bl["text"], bl["src"]) for bl in e["blocks"]], [("Верхний текст", 0), (GOOD, 2)])
        self.assertEqual((e["date"], e["likes"]), (1_700_000_001, 10))

    def test_a_bake_is_made_once(self):
        first = bake.bake(["one"])
        again = bake.bake(["ONE"])  # names are case-insensitive
        self.assertTrue(again["cached"])
        self.assertEqual(again["key"], first["key"])
        self.assertEqual(len(list(bake.DIR.iterdir())), 1)

    def test_new_input_new_bake(self):
        keys = {bake.bake(["one"])["key"], bake.bake(["one"], {"max_chars": 50})["key"]}
        settings.save({"min_score": 0.6})
        keys.add(bake.bake(["one"])["key"])
        time.sleep(0.01)  # another file time, should the size be the same
        e = annotations.load("one")
        e["-1_2"]["blocks"][0]["box"][0] = 101
        annotations.save("one", e, {})
        info = bake.bake(["one"])
        keys.add(info["key"])
        self.assertEqual(len(keys), 4)
        self.assertEqual(bake.Bake(info["path"]).entry(1)["blocks"][0]["box"][0], 101)

    def test_list_and_outdated(self):
        old = bake.bake(["one"])
        settings.save({"min_score": 0.6})
        new = bake.bake(["one"])
        listed = {i["key"]: i for i in bake.list_all()}
        self.assertEqual(set(listed), {old["key"], new["key"]})
        self.assertTrue(listed[old["key"]]["outdated"])
        self.assertFalse(listed[new["key"]]["outdated"])
        datasets.delete("one")
        self.assertTrue(all(i["outdated"] for i in bake.list_all()))

    def test_broken_file_is_listed_and_deleted(self):
        bake.DIR.mkdir()
        (bake.DIR / "0123456789abcdef.bake").write_bytes(b"junk")
        (listed,) = bake.list_all()
        self.assertIn("error", listed)
        self.assertTrue(bake.delete("0123456789abcdef"))
        self.assertFalse(bake.delete("0123456789abcdef"))
        with self.assertRaises(ValueError):
            bake.delete("../settings")

    def test_nothing_to_bake(self):
        with self.assertRaises(ValueError):
            bake.bake(["one"], {"min_blocks": 3})
        self.assertFalse(bake.DIR.exists() and any(bake.DIR.iterdir()))

    def test_load_is_kept_until_the_file_changes(self):
        key = bake.bake(["one"])["key"]
        self.assertIs(bake.load(key), bake.load(key))
        bake.delete(key)
        with self.assertRaises(FileNotFoundError):
            bake.load(key)


class Options(Base):
    def test_filters(self):
        self.dataset("ds", [
            (post(1), entry(caption(100))),
            (post(2), entry(caption(100, "Ой"))),                        # 2 characters
            (post(3), entry(caption(100, "Я " * 70))),                   # 70: spaces don't count
            (post(4), entry(caption(100, "Длинный " * 20))),             # 140
            (post(5), entry(caption(100), caption(300), caption(500))),  # 3 blocks
        ])
        info = bake.bake(["ds"], {"min_chars": 3, "max_chars": 120, "max_blocks": 2})
        self.assertEqual((info["posts"], info["usable"]), (2, 5))
        self.assertEqual(info["skipped"], {"watermarks": 0, "area": 0, "blocks": 1, "chars": 2, "duplicates": 0, "unfit": 0})
        b = bake.Bake(info["path"])
        self.assertEqual([b.entry(i)["id"] for i in range(len(b))], [1, 3])

    def test_watermarks(self):
        self.dataset("ds", [
            (post(1), entry(caption(100, "@memepaga"), caption(300, "Первый текст"), caption(500, "Второй текст"))),
            (post(2), entry(caption(100, "Группа\n@group"), caption(300, "54 4,4K 51,2K"))),  # nothing else: the post is left out
            (post(3), entry(caption(100, "Третий текст"))),
        ])
        info = bake.bake(["ds"], {"max_blocks": 2, "debug": True})  # the watermark isn't counted
        self.assertEqual((info["posts"], info["skipped"]["watermarks"]), (2, 1))
        es = bake.Bake(info["path"]).entries()
        self.assertEqual([[b["text"] for b in e["blocks"]] for e in es], [["Первый текст", "Второй текст"], ["Третий текст"]])
        self.assertEqual(es[0]["blocks"][0]["src"], 1, "the block's id in the annotations")
        kept = bake.bake(["ds"], {"skip_watermarks": False})
        self.assertEqual((kept["posts"], kept["blocks"]), (3, 6))

    def test_block_area(self):
        small = lambda y, x1=151: ([100, y, x1, y + 17], "ETHIGH", None)  # 0.11% of the image
        big = ([0, 400, 1000, 700], "Большой текст", None)              # 37.5%
        self.dataset("ds", [(post(1), entry(caption(100, "Первый текст"), small(300), big)),
                            (post(2), entry(small(300))),  # nothing else: the post is left out
                            (post(3), entry(caption(100, "Третий текст")))])
        texts = lambda **o: [[b["text"] for b in e["blocks"]] for e in
                             bake.Bake(bake.bake(["ds"], {"debug": True, **o})["path"]).entries()]
        self.assertEqual(texts(), [["Первый текст", "Большой текст"], ["Третий текст"]])
        self.assertEqual(texts(max_area=30.5, max_blocks=1), [["Первый текст"], ["Третий текст"]], "filtered ones aren't counted")
        self.assertEqual(len(texts(min_area=0)), 3)
        self.assertEqual(bake.bake(["ds"])["skipped"]["area"], 1)

    def test_bakes_from_before_an_option_are_still_found(self):
        self.dataset("ds", [(post(1), entry(caption(100)))])
        names, cfg = ["ds"], settings.load()
        new = bake.check_options(bake.ADDED_LATER)
        old = {k: v for k, v in new.items() if k not in bake.ADDED_LATER}
        self.assertEqual(bake.cache_key(names, old, cfg), bake.cache_key(names, new, cfg))
        self.assertNotEqual(bake.cache_key(names, old, cfg), bake.cache_key(names, {**new, "min_area": 0.5}, cfg))

    def test_another_watermark_algorithm_is_another_bake(self):
        self.dataset("ds", [(post(1), entry(caption(100)))])
        on, off = bake.bake(["ds"])["key"], bake.bake(["ds"], {"skip_watermarks": False})["key"]
        with mock.patch.object(watermark, "VERSION", watermark.VERSION + 1):
            self.assertEqual({i["key"]: i["outdated"] for i in bake.list_all()}, {on: True, off: False})
            self.assertFalse(bake.bake(["ds"])["cached"])

    def test_duplicates_keep_the_most_liked(self):
        self.dataset("a", [(post(1, likes=5), entry(caption(100, "Тот же мем, тот же текст"))),
                           (post(2, likes=1), entry(caption(100, "Ой")))])
        self.dataset("b", [(post(7, likes=50, owner=-2), entry(caption(300, "тот же МЕМ\nтот же текст!"))),
                           (post(8, owner=-2), entry(caption(100, "Ой")))], owner=-2)
        info = bake.bake(["a", "b"], {"min_chars": 1})
        self.assertEqual(info["skipped"]["duplicates"], 1)
        b = bake.Bake(info["path"])
        kept = [(b.entry(i)["dataset"], b.entry(i)["id"]) for i in range(len(b))]
        self.assertEqual(kept, [("a", 2), ("b", 7), ("b", 8)], "short texts aren't duplicates")
        self.assertEqual(bake.bake(["a", "b"], {"min_chars": 1, "skip_duplicates": False})["posts"], 4)

    def test_bad_options(self):
        for bad in ({"min_chars": 10, "max_chars": 5}, {"min_blocks": 0}, {"max_chars": 1.5}, {"debug": 1},
                    {"max_blocks": True}, {"nope": 1}, {"min_area": 5, "max_area": 2}, {"min_area": -1}, {"max_area": float("nan")}, {"max_chars": float("inf")}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bake.check_options(bad)
        self.assertEqual(bake.check_options({"max_chars": 50.0})["max_chars"], 50)
        self.assertEqual(bake.check_options({"min_area": 1, "max_area": 30.5})["max_area"], 30.5)

    def test_unfit_post_is_left_out(self):
        self.dataset("ds", [(post(1), entry(caption(100))), (post(2), entry(caption(100), w=70_000))])
        info = bake.bake(["ds"], {"min_area": 0})
        self.assertEqual((info["posts"], info["skipped"]["unfit"]), (1, 1))


class RandomMeme(Base):
    def test_donors_of_a_similar_shape(self):
        wide = lambda n: caption(100, f"Широкий {n}")
        square = lambda n: ([100, 100, 300, 300], f"Квадратный {n}", None)
        items = [(post(i), entry(wide(i) if i % 2 else square(i))) for i in range(1, 41)]
        items.append((post(99), entry(wide(99), square(99))))
        self.dataset("ds", items)
        b = bake.Bake(bake.bake(["ds"])["path"])
        base = len(b) - 1  # the post with a wide block and a square one
        rng = random.Random(1)
        for _ in range(50):
            donors = [b.random_donor(base, j, rng=rng) for j in range(2)]
            self.assertTrue(all(p != base for p, _ in donors))
            self.assertEqual([b.entry(p)["blocks"][j]["box"] for p, j in donors], [wide(0)[0], square(0)[0]])

    def test_random_meme(self):
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"), caption(400))) for i in range(1, 6)])
        b = bake.Bake(bake.bake(["ds"])["path"])
        for seed in range(20):
            base, donors = b.random_meme(random.Random(seed))
            self.assertEqual(len(donors), 2)
            posts = [p for p, _ in donors]
            self.assertNotIn(base, posts)
            self.assertEqual(len(set(posts)), 2, "a different post for each block")

    def test_a_single_post_gives_its_own_blocks(self):
        self.dataset("ds", [(post(1), entry(caption(100), caption(400)))])
        b = bake.Bake(bake.bake(["ds"])["path"])
        self.assertEqual(b.random_meme()[0], 0)
        self.assertEqual(b.random_donor(0, 1)[0], 0)
        with self.assertRaises(IndexError):
            b.random_donor(0, 2)


    def test_donors_from_another_bake(self):
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"), *[caption(250 * k, f"Ещё {k}.{i}") for k in range(1, 1 + i % 3)]))
                            for i in range(1, 10)])
        b, d = (bake.Bake(bake.bake(["ds"], o)["path"]) for o in ({"max_blocks": 1}, {"min_blocks": 2}))
        self.assertEqual((len(b), len(d)), (3, 6))
        for seed in range(20):
            base, donors = b.random_meme(random.Random(seed), donors_from=d)
            self.assertEqual((b.block_count(base), len(donors)), (1, 1))
            self.assertLess(donors[0][1], d.block_count(donors[0][0]))
        # the base is in both bakes, under different numbers: it's no donor for itself
        all_, d = bake.Bake(bake.bake(["ds"])["path"]), d
        for seed in range(50):
            base, donors = all_.random_meme(random.Random(seed), donors_from=d)
            self.assertNotIn(all_.entry(base)["key"], [d.entry(p)["key"] for p, _ in donors])
            self.assertEqual(len({p for p, _ in donors}), len(donors))

    def test_find(self):
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"))) for i in (5, 7)])
        b = bake.Bake(bake.bake(["ds"])["path"])
        for i in range(2):
            self.assertEqual(b.find(b.entry(i)["owner_id"], b.entry(i)["id"]), i)
        self.assertIsNone(b.find(-1, 6))


class FileFormat(Base):
    def test_the_index_is_read_without_the_posts(self):
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"))) for i in range(1, 4)])
        path = Path(bake.bake(["ds"])["path"])
        data = path.read_bytes()
        head = bake.HEADER.unpack_from(data)
        self.assertEqual(head[:5], (b"MEMEBAKE", bake.FORMAT, 0, 3, 3))
        meta = json.loads(data[bake.HEADER.size:bake.HEADER.size + head[5]])
        self.assertEqual(meta["options"], bake.check_options({}))
        b = bake.Bake(path)
        path.write_bytes(data[:head[7]])  # the posts cut off: the index is still all there is to read
        self.assertEqual(bake.info(path)["posts"], 3)
        self.assertEqual(b.sizes.tolist(), [[800, 80]] * 3)
        with self.assertRaises(ValueError):
            bake.Bake(path)  # but it's broken

    def test_not_a_bake(self):
        p = Path(self.tmp.name) / "x.bake"
        p.write_bytes(b"PK\x03\x04 something else")
        with self.assertRaises(ValueError):
            bake.Bake(p)


if __name__ == "__main__":
    unittest.main()
