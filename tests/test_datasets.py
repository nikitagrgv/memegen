"""Dataset names and storage (datasets.py), in a temporary data folder."""
import json
import tempfile
import unittest
from pathlib import Path

import datasets


class Names(unittest.TestCase):
    def test_good(self):
        for name in ("yaznayumir", "Мемы 2024", "a.b-c_d", "x" * 64):
            self.assertEqual(datasets.check_name(f"  {name} "), name)

    def test_bad(self):
        for name in ("", "   ", "..", "../x", "a/b", "a\\b", "_x", "-x", ".x", "x.", "con", "CON.txt", "lpt1",
                     "x" * 65, "a:b", "a*", "a,b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                datasets.check_name(name)


class Storage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old, datasets.DATA_DIR = datasets.DATA_DIR, Path(self.tmp.name)

    def tearDown(self):
        datasets.DATA_DIR = self.old
        self.tmp.cleanup()

    def test_save_load_delete(self):
        posts = [{"id": 2, "owner_id": -1, "text": "привет\nмир"}, {"id": 1, "owner_id": -1, "text": ""}]
        meta = {"source": "vk.com/x", "group": {"name": "X"}, "fetched_at": 1, "reactions": {}, "name": "ignored"}
        self.assertEqual(datasets.save("Memes", meta, posts), "Memes")
        self.assertEqual(datasets.names(), ["Memes"])
        d = datasets.load("memes")  # names are case-insensitive
        self.assertEqual((d.name, d.posts, d.meta["post_count"], d.meta["format"]), ("Memes", posts, 2, 1))
        raw = (datasets.DATA_DIR / "Memes" / "posts.json").read_text("utf-8")
        self.assertEqual(json.loads(raw), posts)
        self.assertEqual(len(raw.splitlines()), 4, "one post per line")
        self.assertTrue(datasets.delete("MEMES"))
        self.assertFalse(datasets.delete("memes"))
        self.assertEqual(datasets.names(), [])

    def test_saving_again_keeps_the_existing_name_and_other_files(self):
        datasets.save("Memes", {}, [])
        (datasets.DATA_DIR / "Memes" / "annotations.json").write_text("{}", "utf-8")
        self.assertEqual(datasets.save("MEMES", {}, [{"id": 1}]), "Memes")
        self.assertTrue((datasets.DATA_DIR / "Memes" / "annotations.json").exists())
        self.assertEqual(datasets.load("memes").posts, [{"id": 1}])

    def test_missing(self):
        with self.assertRaises(FileNotFoundError):
            datasets.load("nope")
        self.assertEqual(datasets.list_all(), [])


if __name__ == "__main__":
    unittest.main()
