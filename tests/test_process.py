"""The annotator's run (annotator/process.py) with a fake detector and fake downloads: which images
are kept on disk, that posts found not usable aren't downloaded again, several datasets in turns,
detection in parallel."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import annotations
import datasets
import imgutil
import settings
from annotator import process
from tests.test_imgutil import http_error

USABLE_W, INVALID_W = 100, 200  # the fake detector finds text only on 100 px wide images


def jpeg(width: int) -> bytes:
    return cv2.imencode(".jpg", np.full((50, width, 3), 128, np.uint8))[1].tobytes()


def post(i: int, width: int) -> dict:
    return {"id": i, "owner_id": -1, "date": i, "likes": 1,
            "atts": [{"t": "photo", "thumb": f"https://vk/{width}/{i}s.jpg", "full": f"https://vk/{width}/{i}.jpg"}]}


class FakeDetector:
    def __init__(self, status=None, threads=None):
        pass

    def __call__(self, img):
        if img.shape[1] != USABLE_W:
            return {"lines": [], "blocks": [], "fitted": True}
        line = {"box": [10, 10, 90, 40], "text": "НАДПИСЬ", "score": 0.9}
        return {"lines": [line], "blocks": [{**line, "lines": [0]}], "fitted": True}


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [(datasets, "DATA_DIR", Path(self.tmp.name)), (settings, "FILE", Path(self.tmp.name) / "s.json"),
                        (process, "Detector", FakeDetector), (imgutil, "download", self.download),
                        (process, "DETECT_WORKERS", process.DETECT_WORKERS), (process, "AHEAD", process.AHEAD)]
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
        totals = {"processed": 3, "failed": 0, "removed": 0}
        self.assertEqual(result, {**totals, "datasets": {"ds": totals}})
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
        ahead, test, lock = [], self, threading.Lock()

        class Counting(FakeDetector):
            calls = 0

            def __call__(self, img):
                with lock:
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

    def test_several_datasets_in_turns(self):
        datasets.save("other", {}, [post(i, USABLE_W) for i in range(10, 14)])
        process.DETECT_WORKERS, process.AHEAD = 1, 1  # one image at a time: downloads in the order of the run
        result = process.run(["ds", "OTHER", "ds"], status=lambda t: None)
        self.assertEqual([u.split("/")[-1] for u in self.downloads],
                         ["3.jpg", "13.jpg", "2.jpg", "12.jpg", "1.jpg", "11.jpg", "10.jpg"], "newest first in each")
        self.assertEqual((result["processed"], list(result["datasets"])), (7, ["ds", "other"]))
        self.assertEqual(result["datasets"]["other"], {"processed": 4, "failed": 0, "removed": 0})
        self.assertEqual(sorted(annotations.load("ds")), ["-1_1", "-1_2", "-1_3"])
        self.assertEqual(len(annotations.load("other")), 4)
        self.assertEqual(len(list((datasets.folder("other") / "images").iterdir())), 4)

    def test_order(self):
        posts = [{**post(i, USABLE_W), "likes": likes} for i, likes in ((1, 5), (2, 9), (3, 1), (4, 7))]
        process.DETECT_WORKERS, process.AHEAD = 1, 1
        for order, want in ((None, "4321"), ({"by": "likes"}, "2413"), ({"by": "date", "desc": False}, "1234")):
            datasets.save("ds", {}, posts)
            self.downloads.clear()
            process.run("ds", redo=True, keep_images=False, order=order, status=lambda t: None)
            self.assertEqual("".join(u.split("/")[-1][0] for u in self.downloads), want)
        with self.assertRaises(ValueError):
            process.run("ds", order={"by": "size"}, status=lambda t: None)

    def test_detection_runs_in_parallel(self):
        datasets.save("big", {}, [post(i, USABLE_W) for i in range(8)])
        process.DETECT_WORKERS = 2
        both = threading.Barrier(2, timeout=5)  # breaks unless two images are detected at the same time
        made = []

        class Parallel(FakeDetector):
            def __init__(self, status=None, threads=None):
                made.append(threads)

            def __call__(self, img):
                both.wait()
                return super().__call__(img)

        process.Detector = Parallel
        self.assertEqual(process.run("big", status=lambda t: None)["failed"], 0)
        self.assertEqual(made, [process.DETECT_THREADS] * 2, "a detector for each thread")

    def test_round_robin(self):
        self.assertEqual(process.round_robin([[1, 2, 3], [], ["a"], ["x", "y"]]), [1, "a", "x", 2, "y", 3])
        self.assertEqual(process.round_robin([]), [])

    def loosen(self):
        """Make the dataset's entries like those from before the boxes were fitted."""
        entries = annotations.load("ds")
        for e in entries.values():
            e.pop("fitted")
        entries["-1_1"]["blocks"][0]["text"] = "FOUND BEFORE"
        annotations.save("ds", entries, {})

    def test_old_entries_get_their_boxes_fitted(self):
        process.run("ds", keep_images=False, status=lambda t: None)
        self.loosen()
        with mock.patch.object(FakeDetector, "__call__", side_effect=AssertionError("the text isn't looked for again")), \
                mock.patch("annotator.detect.tighten", lambda img, box: [box[0] + 5, box[1] + 5, box[2] - 5, box[3] - 5]):
            result = process.run("ds", keep_images=False, status=lambda t: None)
        self.assertEqual((result["processed"], result["failed"]), (2, 0), "the post without text has nothing to fit")
        e = annotations.load("ds")["-1_1"]
        self.assertEqual((e["blocks"][0]["box"], e["lines"][0]["box"]), ([15, 15, 85, 35], [15, 15, 85, 35]))
        self.assertEqual((e["blocks"][0]["text"], e["w"], e["url"]), ("FOUND BEFORE", 100, "https://vk/100/1.jpg"))
        self.assertEqual(process.run("ds", keep_images=False, status=lambda t: None)["processed"], 0, "once")

    def test_old_entries_survive_a_timeout_but_not_a_404(self):
        process.run("ds", keep_images=False, status=lambda t: None)
        self.loosen()
        before = annotations.load("ds")["-1_1"]
        errors = {"1.jpg": TimeoutError("timed out"), "3.jpg": http_error(404, "x")}
        imgutil.download = lambda url: (_ for _ in ()).throw(errors[url.split("/")[-1]])
        self.assertEqual(process.run("ds", keep_images=False, status=lambda t: None)["failed"], 2)
        self.assertEqual(annotations.load("ds")["-1_1"], before, "tried again next time")
        self.assertEqual(annotations.load("ds")["-1_3"]["kind"], "not_found", "no meme can be made of it any more")

    def test_404_is_not_retried_unless_asked(self):
        real, self.missing = self.download, True

        def download(url):
            if "/3." in url and self.missing:
                self.downloads.append(url)
                raise http_error(404, url)
            return real(url)

        imgutil.download = download
        self.assertEqual(process.run("ds", status=lambda t: None)["failed"], 1)
        self.assertEqual(annotations.load("ds")["-1_3"]["kind"], "not_found")
        self.assertEqual(annotations.check(annotations.load("ds")["-1_3"], settings.load())["reason"], "not_found")
        self.assertEqual(process.run("ds", status=lambda t: None)["processed"], 0, "a 404 isn't retried by default")
        self.assertEqual(process.run("ds", retry={"temporary"}, status=lambda t: None)["processed"], 0)
        self.assertEqual(len(self.downloads), 3)

        self.missing = False
        self.assertEqual(process.run("ds", retry={"not_found"}, status=lambda t: None),
                         {"processed": 1, "failed": 0, "removed": 0, "datasets": {"ds": {"processed": 1, "failed": 0, "removed": 0}}})
        self.assertIn("image", annotations.load("ds")["-1_3"])

    def test_failed_post_is_retried_when_its_image_address_changes(self):
        imgutil.download = lambda url: (_ for _ in ()).throw(http_error(404, url))
        process.run("ds", status=lambda t: None)
        imgutil.download = self.download
        self.assertEqual(process.run("ds", status=lambda t: None)["processed"], 0)
        refetched = datasets.load("ds").posts
        refetched[0]["atts"][0]["full"] = f"https://vk/{USABLE_W}/1-new.jpg"  # the dataset fetched again
        datasets.save("ds", {}, refetched)
        self.assertEqual(process.run("ds", status=lambda t: None)["processed"], 1)
        self.assertEqual(self.downloads, [f"https://vk/{USABLE_W}/1-new.jpg"])

    def test_temporary_errors_are_retried_only_if_asked(self):
        imgutil.download = lambda url: (_ for _ in ()).throw(TimeoutError("timed out"))
        process.run("ds", status=lambda t: None)
        self.assertEqual({e["kind"] for e in annotations.load("ds").values()}, {"temporary"})
        self.assertEqual(process.run("ds", retry=set(), status=lambda t: None)["processed"], 0)
        self.assertEqual(process.run("ds", status=lambda t: None)["processed"], 3, "retried by default")

    def test_failed_download_is_retried(self):
        real = self.download
        imgutil.download = lambda url: (_ for _ in ()).throw(OSError("timed out")) if "/3." in url else real(url)
        self.assertEqual(process.run("ds", status=lambda t: None)["failed"], 1)
        imgutil.download = real
        self.assertEqual(process.run("ds", status=lambda t: None)["processed"], 1)
        self.assertIn("image", annotations.load("ds")["-1_3"])


if __name__ == "__main__":
    unittest.main()
