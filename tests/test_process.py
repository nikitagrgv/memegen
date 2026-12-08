"""The annotator's run (annotator/process.py) with a fake detector and fake downloads: which images
are kept on disk, and that posts found not usable aren't downloaded again."""
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import annotations
import datasets
import imgutil
import settings
from annotator import process

USABLE_W, INVALID_W = 100, 200  # the fake detector finds text only on 100 px wide images


def jpeg(width: int) -> bytes:
    return cv2.imencode(".jpg", np.full((50, width, 3), 128, np.uint8))[1].tobytes()


def post(i: int, width: int) -> dict:
    return {"id": i, "owner_id": -1, "date": i, "likes": 1,
            "atts": [{"t": "photo", "thumb": f"https://vk/{width}/{i}s.jpg", "full": f"https://vk/{width}/{i}.jpg"}]}


class FakeDetector:
    def __init__(self, status=None):
        pass

    def __call__(self, img):
        if img.shape[1] != USABLE_W:
            return {"lines": [], "blocks": []}
        line = {"box": [10, 10, 90, 40], "text": "НАДПИСЬ", "score": 0.9}
        return {"lines": [line], "blocks": [{**line, "lines": [0]}]}


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [(datasets, "DATA_DIR", Path(self.tmp.name)), (settings, "FILE", Path(self.tmp.name) / "s.json"),
                        (process, "Detector", FakeDetector), (imgutil, "download", self.download)]
        self.saved = [(obj, attr, getattr(obj, attr)) for obj, attr, _ in self.patches]
        for obj, attr, value in self.patches:
            setattr(obj, attr, value)
        self.downloads = []
        posts = [post(1, USABLE_W), post(2, INVALID_W), post(3, USABLE_W), {"id": 4, "owner_id": -1, "date": 4, "atts": []}]
        datasets.save("ds", {}, posts)
        self.folder = datasets.folder("ds")

    def tearDown(self):
        for obj, attr, value in self.saved:
            setattr(obj, attr, value)
        self.tmp.cleanup()

    def download(self, url):
        self.downloads.append(url)
        return jpeg(int(url.split("/")[3]))

    def images(self):
        return sorted(f.name for f in (self.folder / "images").glob("*")) if (self.folder / "images").exists() else []

    def test_only_usable_images_are_kept_and_invalid_posts_are_skipped_next_time(self):
        result = process.run("ds", status=lambda t: None)
        self.assertEqual(result, {"processed": 3, "failed": 0, "removed": 0})
        self.assertEqual(self.images(), ["-1_1.jpg", "-1_3.jpg"])
        entries = annotations.load("ds")
        self.assertEqual(sorted(entries), ["-1_1", "-1_2", "-1_3"])
        self.assertNotIn("image", entries["-1_2"], "the invalid post's image is not kept")
        self.assertEqual(entries["-1_2"]["url"], "https://vk/200/2.jpg")
        self.assertEqual(len(self.downloads), 3)

        self.assertEqual(process.run("ds", status=lambda t: None)["processed"], 0, "nothing new to do")
        self.assertEqual(len(self.downloads), 3, "the invalid post isn't downloaded again")

    def test_without_keeping_images(self):
        process.run("ds", keep_images=False, status=lambda t: None)
        self.assertEqual(self.images(), [])
        self.assertTrue(all("image" not in e for e in annotations.load("ds").values()))
        self.assertFalse((self.folder / "images").exists())

    def test_turning_keep_off_later_removes_the_copies(self):
        process.run("ds", status=lambda t: None)
        (self.folder / "images" / "leftover.jpg.part").write_bytes(b"x")
        self.assertEqual(process.run("ds", keep_images=False, status=lambda t: None)["removed"], 3)
        self.assertEqual(self.images(), [])

    def test_redo_uses_the_kept_copies(self):
        process.run("ds", status=lambda t: None)
        process.run("ds", redo=True, status=lambda t: None)
        self.assertEqual(len(self.downloads), 3 + 1, "only the invalid post, which has no copy, is downloaded again")

    def test_stricter_settings_remove_copies_of_posts_no_longer_usable(self):
        process.run("ds", status=lambda t: None)
        settings.save({"min_letters": 20})  # "НАДПИСЬ" has 7 letters: now junk, so no post is usable
        self.assertEqual(process.run("ds", status=lambda t: None)["removed"], 2)
        self.assertEqual(self.images(), [])

    def test_downloads_stay_a_few_images_ahead_of_the_detector(self):
        datasets.save("big", {}, [post(i, USABLE_W) for i in range(60)])
        ahead, test = [], self

        class Counting(FakeDetector):
            calls = 0

            def __call__(self, img):
                Counting.calls += 1
                ahead.append(len(test.downloads) - Counting.calls)
                return super().__call__(img)

        process.Detector = Counting
        process.run("big", keep_images=False, status=lambda t: None)
        self.assertEqual(Counting.calls, 60)
        self.assertLessEqual(max(ahead), process.AHEAD, "a slow detector doesn't pile up downloads in memory")

    def test_images_a_stopped_run_downloaded_are_used_next_time(self):
        (self.folder / "images").mkdir()
        imgutil.write_bytes(self.folder / "images" / "-1_3.jpg", jpeg(USABLE_W))  # downloaded, not processed

        def stop(done, total):
            raise KeyboardInterrupt  # the page went away after the first post

        with self.assertRaises(KeyboardInterrupt):
            process.run("ds", status=lambda t: None, progress=stop)
        self.assertIn("-1_3.jpg", self.images(), "kept for the next run")
        process.run("ds", status=lambda t: None)
        self.assertNotIn("https://vk/100/3.jpg", self.downloads, "not downloaded again")
        self.assertEqual(annotations.load("ds")["-1_3"]["image"], "images/-1_3.jpg")

    def test_failed_download_is_retried(self):
        real = self.download
        imgutil.download = lambda url: (_ for _ in ()).throw(OSError("timed out")) if "/3." in url else real(url)
        self.assertEqual(process.run("ds", status=lambda t: None)["failed"], 1)
        imgutil.download = real
        self.assertEqual(process.run("ds", status=lambda t: None)["processed"], 1)
        self.assertIn("image", annotations.load("ds")["-1_3"])


if __name__ == "__main__":
    unittest.main()
