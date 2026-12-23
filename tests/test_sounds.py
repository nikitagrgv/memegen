"""The library of funny sounds (shorts/sounds.py), in a temporary folder; the web is replaced."""
import contextlib
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import numpy as np

import imgutil
from shorts import sounds
from shorts.render import write_wav
from shorts.sfx import RATE

BUTTON = """<div class="instant"><button class="small-button" onclick="play('/media/sounds/{0}.mp3', 'loader-1', '{0}-123')" title="Play"></button>
<a href="/ru/instant/{0}-123/" class="instant-link link-secondary">{1}</a>
<button onclick="share('{1}', 'https://site/ru/instant/{0}-123/', '/media/sounds/{0}.mp3', '{0}-123')"></button></div>"""


def tone(seconds, volume=0.5, before=0.0, after=0.0):
    t = np.arange(round(seconds * RATE)) / RATE
    s = np.concatenate([np.zeros(round(before * RATE)), volume * np.sin(2 * np.pi * 440 * t), np.zeros(round(after * RATE))])
    return np.repeat(s[:, None], 2, axis=1).astype(np.float32)


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.out = Path(tmp.name) / "sounds", io.StringIO()
        for p in (mock.patch.object(sounds, "DIR", self.dir), mock.patch.object(imgutil, "download", self.download),
                  contextlib.redirect_stdout(self.out)):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        write_wav(Path(tmp.name) / "tone.wav", tone(1, before=0.5, after=0.5))
        self.audio = (Path(tmp.name) / "tone.wav").read_bytes()
        self.web, self.asked = {}, []

    def download(self, url):
        self.asked.append(url)
        if url not in self.web:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        if isinstance(self.web[url], Exception):
            raise self.web[url]
        return self.web[url]

    def site(self, host, *pages):
        """pages: lists of the sounds' names."""
        for n, names in enumerate(pages, 1):
            self.web[f"https://{host}/" + (f"?page={n}" if n > 1 else "")] = "".join(BUTTON.format(x, x.upper()) for x in names).encode()
            self.web |= {f"https://{host}/media/sounds/{x}.mp3": self.audio for x in names}
        return f"https://{host}/"

    def own(self, name, data=None):
        (self.dir / "own").mkdir(parents=True, exist_ok=True)
        (self.dir / "own" / name).write_bytes(self.audio if data is None else data)

    titles = staticmethod(lambda: sorted(s["title"] for s in sounds.library()))


class Pages(unittest.TestCase):
    def test_myinstants(self):
        page = BUTTON.format("a_b", "Tom &amp; Jerry") + BUTTON.format("c", "Ağla")
        self.assertEqual(sounds.page_sounds(page, "https://site/ru/index/tr/"),
                         {"https://site/media/sounds/a_b.mp3": "Tom & Jerry", "https://site/media/sounds/c.mp3": "Ağla"})

    def test_any_page_with_links(self):
        page = '<a href="files/Bruh%20sound-1.mp3">x</a> <audio src="https://cdn.x/y.mp3"> <a href="javascript:z.mp3">'
        self.assertEqual(sounds.page_sounds(page, "https://site/list/"),
                         {"https://site/list/files/Bruh%20sound-1.mp3": "Bruh sound 1", "https://cdn.x/y.mp3": "y"})

    def test_addresses_of_pages(self):
        self.assertEqual(sounds._page("https://x/a b/?q=1&page=7", 1), "https://x/a%20b/?q=1")
        self.assertEqual(sounds._page("https://x/a%20b/", 3), "https://x/a%20b/?page=3")

    def test_bad_sources(self):
        self.assertEqual(sounds.check_sources([" https://x/ ", "", "https://x/"]), ["https://x/"])
        for bad in ("https://x/", [1], ["file:///C:/x"], ["x.com"], None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sounds.check_sources(bad)


class Fetching(Folder):
    def test_every_source_gets_its_share(self):
        r = sounds.refresh([self.site("one", list("abcdef")), self.site("two", list("xyz"))], 4)
        self.assertEqual(r, {"added": 4, "problems": []})
        self.assertEqual(self.titles(), ["A", "B", "X", "Y"])
        s = sounds.library()[0]
        self.assertAlmostEqual(s["seconds"], 1.05, delta=0.03, msg="without the silence")
        self.assertTrue(sounds.path_of(s["id"]).is_file())

    def test_only_new_ones_from_deeper_pages(self):
        site = [self.site("one", ["a", "b"], ["c", "d"], ["e"])]
        self.assertEqual(sounds.refresh(site, 2)["added"], 2)
        self.assertEqual(sounds.refresh(site, 2)["added"], 2)
        self.assertEqual(self.titles(), ["A", "B", "C", "D"])
        r = sounds.refresh(site, 5)
        self.assertEqual(r["added"], 1)
        self.assertIn("only 1 sounds", r["problems"][0])

    def test_replacing(self):
        site = [self.site("one", ["a", "b"], ["c"])]
        self.own("mine.wav")
        sounds.refresh(site, 2)
        sounds.refresh(site, 1, replace=True)
        self.assertEqual(self.titles(), ["C", "mine"])
        self.assertEqual(len(list((self.dir / "files").iterdir())), 1)
        self.assertEqual(sounds.refresh(site, 5, replace=True)["added"], 0, "the old ones don't come back")
        self.assertEqual(self.titles(), ["C", "mine"], "nothing new: nothing is thrown away")

    def test_a_site_without_pages(self):
        site = self.site("one", ["a", "b"])
        self.web["https://one/?page=2"] = self.web[site]
        self.assertEqual(sounds.refresh([site], 9)["added"], 2)
        self.assertNotIn("https://one/?page=3", self.asked)

    def test_a_site_that_lets_no_programs_in(self):
        self.web["https://closed/"] = urllib.error.HTTPError("https://closed/", 403, "Forbidden", None, None)
        r = sounds.refresh(["https://closed/", self.site("one", ["a"])], 1)
        self.assertEqual(r["added"], 1, "the others are still used")
        self.assertRegex(r["problems"][0], "closed doesn't let programs in.*sounds/own")

    def test_broken_sounds_are_skipped(self):
        site = self.site("one", ["a", "b", "c", "d"])
        self.web["https://one/media/sounds/a.mp3"] = b"<html>not a sound"
        self.web["https://one/media/sounds/b.mp3"] = b"#EXTM3U\n#EXTINF:1,\nhttps://one/media/sounds/c.mp3\n"  # a playlist
        del self.web["https://one/media/sounds/c.mp3"]
        self.assertEqual(sounds.refresh([site], 4)["added"], 1)
        self.assertEqual(self.titles(), ["D"])
        self.assertEqual(len(list((self.dir / "files").iterdir())), 1)

    def test_those_that_came_before_stopping_are_kept(self):
        def closed(done, total):
            raise BrokenPipeError
        with self.assertRaises(BrokenPipeError):
            sounds.refresh([self.site("one", ["a", "b"])], 2, progress=closed)
        self.assertGreaterEqual(len(sounds.library()), 1)

    def test_bad_input(self):
        for sources, count in (([], 5), (["https://x/"], 0), (["https://x/"], True), (["https://x/"], sounds.MAX_NEW + 1)):
            with self.subTest(sources=sources, count=count), self.assertRaises(ValueError):
                sounds.refresh(sources, count)


class Library(Folder):
    def test_own_files(self):
        self.assertEqual(sounds.library(), [])
        self.own("Мой звук.wav")
        self.own("notes.txt")
        self.own("broken.mp3", b"nope")
        (s,) = sounds.library()
        self.assertEqual((s["title"], s["url"], s["file"]), ("Мой звук", None, "own/Мой звук.wav"))
        with self.assertRaises(ValueError):
            sounds.remove(s["id"])
        (self.dir / s["file"]).unlink()
        self.assertEqual(sounds.library(), [])

    def test_removing(self):
        site = self.site("one", ["a", "b"])
        sounds.refresh([site], 2)
        s = sounds.library()[0]
        path = sounds.path_of(s["id"])
        self.assertTrue(sounds.remove(s["id"]))
        self.assertFalse(path.exists())
        self.assertFalse(sounds.remove(s["id"]))
        self.assertIsNone(sounds.path_of(s["id"]))
        self.assertEqual(sounds.refresh([site], 2)["added"], 0, "it isn't fetched again")

    def test_used(self):
        sounds.refresh([self.site("one", ["a", "b"])], 2)
        a, b = sounds.library()
        sounds.mark_used({a["id"]})
        self.assertEqual({s["id"]: s["used"] for s in sounds.library()}, {a["id"]: 1, b["id"]: 0})

    def test_quiet_and_loud_ones_become_alike(self):
        levels = []
        for i, volume in enumerate((0.05, 0.3, 1.0)):
            write_wav(self.dir.parent / "x.wav", tone(1, volume))
            self.own(f"{i}.wav", (self.dir.parent / "x.wav").read_bytes())
        for s in sounds.library():
            samples = sounds.load(s["id"])
            levels.append(float(np.sqrt(np.mean(samples ** 2))))
            self.assertLessEqual(np.abs(samples).max(), 0.97)
        self.assertLess(max(levels) / min(levels), 1.15)

    def test_no_such_sound(self):
        for bad in ("nope", "../index.json", ""):
            with self.assertRaises(ValueError):
                sounds.load(bad)


if __name__ == "__main__":
    unittest.main()
