"""The combinator takes a post's image from disk when it's kept, else from VK."""
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import datasets
import imgutil
from combinator import app


class PostImage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = datasets.DATA_DIR, imgutil.download
        datasets.DATA_DIR = Path(self.tmp.name)
        datasets.save("ds", {}, [{"id": 1, "owner_id": -1, "atts": [{"t": "photo", "full": "https://vk/old.jpg"}]}])
        self.downloads = []
        imgutil.download = self.download
        app._cache.clear()

    def tearDown(self):
        datasets.DATA_DIR, imgutil.download = self.old
        self.tmp.cleanup()

    def download(self, url):
        self.downloads.append(url)
        return cv2.imencode(".png", np.full((60, 80, 3), 200, np.uint8))[1].tobytes()

    def test_local_copy_first(self):
        (datasets.folder("ds") / "images").mkdir()
        imgutil.write_bytes(datasets.folder("ds") / "images" / "-1_1.png", self.download("x"))
        img = app.post_image("ds", "-1_1", {"image": "images/-1_1.png", "url": "https://vk/1.jpg", "w": 80, "h": 60})
        self.assertEqual(img.shape, (60, 80, 3))
        self.assertEqual(self.downloads, ["x"], "nothing downloaded")

    def test_downloaded_when_not_kept_and_cached(self):
        e = {"url": "https://vk/1.jpg", "w": 80, "h": 60}
        app.post_image("ds", "-1_1", e)
        app.post_image("ds", "-1_1", e)
        self.assertEqual(self.downloads, ["https://vk/1.jpg"])

    def test_scaled_to_the_size_the_boxes_are_for(self):
        img = app.post_image("ds", "-1_1", {"url": "https://vk/1.jpg", "w": 160, "h": 120})
        self.assertEqual(img.shape, (120, 160, 3))

    def test_old_entry_without_url_uses_the_post(self):
        app.post_image("ds", "-1_1", {"image": "images/gone.jpg", "w": 80, "h": 60})
        self.assertEqual(self.downloads, ["https://vk/old.jpg"])


if __name__ == "__main__":
    unittest.main()
