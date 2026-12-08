"""Which posts get annotated, and validation of what was found on them."""
import tempfile
import unittest
from pathlib import Path

import annotations
import datasets
import settings

CFG = settings.defaults()  # max 4 blocks, 2 letters, score 0.5, watermark 1%


def photo(n=1):
    return {"t": "photo", "thumb": f"https://x/{n}s.jpg", "full": f"https://x/{n}.jpg", "w": 800, "h": 600}


def block(box, text="Какой-то текст", score=0.9):
    return {"box": box, "lines": [], "text": text, "score": score}


def entry(*blocks, w=1000, h=1000):
    return {"image": "images/x.jpg", "w": w, "h": h, "lines": [], "blocks": list(blocks)}


class SingleImage(unittest.TestCase):
    def test_one_photo(self):
        self.assertEqual(annotations.single_image({"atts": [photo()]}), photo())

    def test_one_photo_and_a_link(self):
        self.assertIsNotNone(annotations.single_image({"atts": [photo(), {"t": "link", "url": "https://x"}]}))

    def test_not_single(self):
        for atts in ([], [photo(1), photo(2)], [photo(), {"t": "video", "thumb": "https://x/v.jpg"}],
                     [photo(), {"t": "doc", "thumb": "https://x/gif.jpg"}], [{"t": "video", "thumb": "https://x/v"}]):
            with self.subTest(atts=atts):
                self.assertIsNone(annotations.single_image({"atts": atts}))

    def test_repost_counts_with_the_original_post(self):
        self.assertIsNotNone(annotations.single_image({"atts": [], "repost": {"atts": [photo()]}}))
        self.assertIsNone(annotations.single_image({"atts": [photo(1)], "repost": {"atts": [photo(2)]}}))


class Check(unittest.TestCase):
    def blocks(self, n):
        return [block([100, 100 + 150 * i, 900, 200 + 150 * i]) for i in range(n)]

    def test_up_to_max_blocks_is_usable(self):
        c = annotations.check(entry(*self.blocks(4)), CFG)
        self.assertEqual((c["texts"], c["problem"]), ([0, 1, 2, 3], None))

    def test_more_than_max_blocks_is_not(self):
        self.assertEqual(annotations.check(entry(*self.blocks(5)), CFG)["problem"], "5 text blocks, max 4")

    def test_max_blocks_is_configurable(self):
        self.assertIsNone(annotations.check(entry(*self.blocks(5)), {**CFG, "max_blocks": 5})["problem"])
        self.assertEqual(annotations.check(entry(*self.blocks(2)), {**CFG, "max_blocks": 1})["problem"],
                         "2 text blocks, max 1")

    def test_junk_and_watermarks_dont_count(self):
        c = annotations.check(entry(
            block([100, 100, 900, 200], "НАСТОЯЩИЙ ТЕКСТ"),
            block([300, 400, 340, 440], "62"),                   # digits only
            block([100, 500, 900, 600], "что-то", score=0.3),    # read badly: probably not text
            block([100, 650, 900, 750], ""),                     # read as nothing
            block([880, 960, 990, 995], "risovach.ru"),          # small, at the edge
        ), CFG)
        self.assertEqual(c["kinds"], ["text", "junk", "junk", "junk", "watermark"])
        self.assertEqual((c["texts"], c["problem"]), ([0], None))

    def test_big_text_at_the_edge_is_not_a_watermark(self):
        self.assertEqual(annotations.check(entry(block([187, 0, 1018, 126])), CFG)["kinds"], ["text"])

    def test_small_label_at_the_side_is_not_a_watermark(self):
        # "every girl wishes": "House" with an arrow at the left edge, 0.77% of the image
        self.assertEqual(annotations.check(entry(block([0, 627, 154, 682], "House"), w=1080, h=1021), CFG)["kinds"], ["text"])

    def test_watermark_on_a_small_image(self):
        # 280×180 meme: the risovach.ru mark in the corner is 0.6% of it
        e = entry(block([113, 0, 168, 34], "ИДИ"), block([104, 142, 178, 179], "НАХУЙ", score=0.59),
                  block([245, 170, 279, 179], "rispvachr", score=0.69), w=280, h=180)
        self.assertEqual(annotations.check(e, CFG)["kinds"], ["text", "text", "watermark"])

    def test_no_text(self):
        self.assertEqual(annotations.check(entry(block([0, 0, 999, 999], "")), CFG)["problem"], "no text")
        self.assertEqual(annotations.check(entry(), CFG)["problem"], "no text")

    def test_failed_download(self):
        self.assertEqual(annotations.check({"error": "URLError: timed out"}, CFG)["problem"], "failed: URLError: timed out")


class Settings(unittest.TestCase):
    def test_bad_values_are_refused(self):
        for name, value in (("max_blocks", 0), ("max_blocks", 2.5), ("max_blocks", True), ("min_score", 2),
                            ("min_score", "0.5"), ("nope", 1)):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                settings.check(name, value)

    def test_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = settings.FILE
            settings.FILE = Path(tmp) / "settings.json"
            try:
                self.assertEqual(settings.load(), settings.defaults())
                settings.save({"max_blocks": 6})
                self.assertEqual(settings.load()["max_blocks"], 6)
                self.assertEqual(settings.FILE.read_text("utf-8").split(), ["{", '"max_blocks":', "6", "}"],
                                 "only changed values are stored")
                settings.save(settings.defaults())
                self.assertEqual(settings.FILE.read_text("utf-8").strip(), "{}")
                settings.FILE.write_text('{"max_blocks": -1, "junk": 1}', "utf-8")  # a broken file: defaults
                self.assertEqual(settings.load(), settings.defaults())
            finally:
                settings.FILE = old


class Storage(unittest.TestCase):
    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = datasets.DATA_DIR
            datasets.DATA_DIR = Path(tmp)
            try:
                datasets.save("Мемы", {"group": {}}, [])
                self.assertEqual(annotations.load("Мемы"), {})
                entries = {"-1_2": entry(block([0, 0, 10, 10], "привет")), "-1_3": {"error": "x"}}
                annotations.save("мемы", entries, {"det": "test"})
                self.assertEqual(annotations.load("МЕМЫ"), entries)
            finally:
                datasets.DATA_DIR = old


if __name__ == "__main__":
    unittest.main()
