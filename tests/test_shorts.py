"""The shorts: how a video is put together (a small real one is made), the page's settings and the server."""
import contextlib
import io
import json
import re
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import datasets
import imgutil
import memes
from poster import prefs as poster_prefs, process
from shorts import app, prefs, render, sounds
from shorts.effects import EFFECTS
from tests.test_bake import Base
from tests.test_sounds import tone
from webui.server import Server

QUICK = {"min_seconds": 0.5, "max_seconds": 1.0, "transition": 0.2}


class Folders(Base):
    """output/ with two memes, a.jpg-like names, and two sounds; all temporary."""

    def setUp(self):
        super().setUp()
        root, self.out = Path(self.tmp.name), io.StringIO()
        for p in (mock.patch.object(memes, "OUTPUT", root / "output"), mock.patch.object(sounds, "DIR", root / "sounds"),
                  contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out)):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        (root / "output").mkdir()
        (root / "sounds" / "own").mkdir(parents=True)
        self.files = ["20261220-101500--1_1.jpg", "20261220-101501--1_2.jpg"]
        for name, color, size in zip(self.files, ((0, 0, 255), (0, 255, 0)), ((300, 500), (900, 400))):
            imgutil.write_jpeg(root / "output" / name, np.full((*size, 3), color, np.uint8))
        for name, seconds in (("short", 0.7), ("long", 3)):
            render.write_wav(root / "sounds" / "own" / f"{name}.wav", tone(seconds))
        self.sound = {s["title"]: s["id"] for s in sounds.library()}


class Timeline(unittest.TestCase):
    def clips(self, *lengths, **video):
        clips = [render.Clip(None, None if s is None else tone(s), "whip") for s in lengths]
        return render.timeline(clips, render.check_video(video))

    def test_as_long_as_the_sound_within_limits(self):
        clips = self.clips(1, 4, 9, None, min_seconds=2, max_seconds=6)
        self.assertEqual([c.hold / render.FPS for c in clips], [2, 4, 6, 2])
        self.assertEqual(len(clips[2].sound), 6 * render.RATE, "cut")
        self.assertLess(np.abs(clips[2].sound[-10:]).max(), 0.01, "faded out")

    def test_one_after_another(self):
        a, b, c = self.clips(None, None, None, min_seconds=2, transition=0.4)
        self.assertEqual((a.first, a.turn, a.cut, a.end), (0, 0, 0, 60), "nothing before the first one")
        self.assertEqual((b.first, b.turn, b.cut, b.end), (60, 12, 66, 126))
        self.assertEqual((c.first, c.end), (126, 192))

    def test_sound_starts_at_the_cut(self):
        clips = self.clips(None, 1, min_seconds=1)
        quiet = render.mix(clips, render.check_video({"fx_volume": 0}))
        start = clips[1].cut * render.RATE // render.FPS
        self.assertEqual(len(quiet), clips[1].end * render.RATE // render.FPS)
        self.assertEqual(np.abs(quiet[:start]).max(), 0)
        self.assertGreater(np.abs(quiet[start:start + 1000]).max(), 0.3)
        loud = render.mix(clips, render.check_video({"fx_volume": 200, "volume": 200}))
        self.assertGreater(np.abs(loud[:start]).max(), 0.1, "the transition's own sound")
        self.assertLessEqual(np.abs(loud).max(), 0.97)

    def test_bad_settings(self):
        for bad in ({"nope": 1}, {"min_seconds": 9, "max_seconds": 3}, {"transition": 0}, {"bounce": 1}, []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                render.check_video(bad or [1])


class Caption(unittest.TestCase):
    def test_no_text(self):
        for text in ("", "  \n "):
            self.assertIsNone(render.draw_caption(text, 72))

    def test_wrapped_or_made_smaller_to_fit(self):
        one = render.draw_caption("привет", 72)
        self.assertEqual((one.shape[1], one.shape[2]), (render.W, 4))
        self.assertGreater(render.draw_caption("раз\nдва", 72).shape[0], one.shape[0])
        for text in ("слово " * 100, "оченьдлинноеслово" * 6, "🔥" * 40):
            with self.subTest(text=text[:20]):
                img = render.draw_caption(text, 72)
                self.assertLess(img.shape[0], render.CAPTION_MAX + 60)
                self.assertEqual(img[:, :20, 3].max(), 0, "nothing at the edge")

    def test_stays_in_place_over_a_frame(self):
        frame = np.full((render.H, render.W, 3), 100, np.uint8)
        text = render.draw_caption("text", 72)
        out = render._put_caption(frame, text)
        self.assertEqual(frame.min(), 100, "the frame isn't changed")
        self.assertEqual((out.min(), out.max()), (0, 255))
        np.testing.assert_array_equal(out[render.TOP + text.shape[0]:], frame[render.TOP + text.shape[0]:])


class Video(Folders):
    def items(self, *sound):
        return [{"file": f, "sound": s, "effect": "flip"} for f, s in zip(self.files, sound)]

    def test_a_video(self):
        heard = []
        v = render.render(self.items(self.sound["short"], None), "привет 🔥", QUICK, progress=lambda *p: heard.append(p))
        path = render.served_video(v["url"])
        self.assertEqual(heard[-1], (39, 39))  # 21 for the first sound, 3 to the middle of the transition, 15
        self.assertEqual((v["seconds"], v["memes"], v["size"]), (1.3, 2, path.stat().st_size))
        video = cv2.VideoCapture(str(path))
        self.assertEqual([video.get(p) for p in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FPS)], [1080, 1920, 30])
        shown = []
        while (frame := video.read())[0]:
            shown.append(frame[1][render.H // 2 + 60, render.W // 2].astype(int))
        video.release()
        self.assertEqual(len(shown), 39)
        np.testing.assert_allclose(shown[5], (0, 0, 255), atol=12)
        np.testing.assert_allclose(shown[-1], (0, 255, 0), atol=12)
        self.assertAlmostEqual(len(sounds.decode(path)) / render.RATE, 1.3, delta=0.1)
        recipe = json.loads(path.with_suffix(".json").read_text("utf-8"))
        self.assertEqual((recipe["caption"], recipe["memes"][0]["sound"]), ("привет 🔥", self.sound["short"]))
        self.assertEqual({s["title"]: s["used"] for s in sounds.library()}, {"short": 1, "long": 0})
        self.assertEqual([x["file"] for x in render.videos()], [v["file"]])

    def test_stopped_halfway_leaves_nothing(self):
        def closed(done, total):
            raise ConnectionAbortedError
        with self.assertRaises(ConnectionAbortedError):
            render.render(self.items(None, None), "", QUICK, progress=closed)
        self.assertEqual(list(render.folder().iterdir()), [])
        self.assertEqual(render.videos(), [])

    def test_ffmpeg_failing_is_told(self):
        with mock.patch.object(render, "W", 1081), self.assertRaisesRegex(ValueError, "ffmpeg couldn't"):
            render.render(self.items(None, None), "", QUICK)  # H.264 takes only even sizes
        self.assertEqual(list(render.folder().iterdir()), [])

    def test_a_random_transition_if_none_is_given(self):
        (item,) = render._check_items([{"file": self.files[0]}])
        self.assertIn(item["effect"], EFFECTS)
        self.assertIsNone(item["sound"])

    def test_bad_items(self):
        good = {"file": self.files[0]}
        for bad in ([], None, [5], [{"file": "gone.jpg"}], [{"file": "../secret/x.jpg"}], [{**good, "effect": "nope"}],
                    [{**good, "sound": "nope"}], [{**good, "sound": 5}], [good] * (render.MAX_MEMES + 1)):
            with self.subTest(bad=str(bad)[:60]), self.assertRaises(ValueError):
                render.render(bad, "", QUICK)


class Settings(Base):
    def test_memes_are_as_in_the_poster_until_changed(self):
        poster_prefs.save({"base": {"max_blocks": 1}, "unticked": ["ds"], "posting": {"count": 50}})
        p = prefs.load()
        self.assertEqual((p["base"]["max_blocks"], p["unticked"], p["making"]["count"]), (1, ["ds"], 5))
        self.assertEqual((p["caption"], p["sources"]), (prefs.CAPTION, prefs.SOURCES))
        p["base"]["max_blocks"], p["caption"], p["sources"] = 2, "", ["https://x/"]
        self.assertEqual(prefs.save(p), p)
        poster_prefs.save({"base": {"max_blocks": 4}})
        self.assertEqual(prefs.load(), p, "its own ones from now on")

    def test_defaults_arent_pinned(self):
        prefs.save({**prefs.load(), "caption": "hi"})
        self.assertNotIn("sources", json.loads((datasets.DATA_DIR / "shorts_prefs.json").read_text("utf-8")))
        self.assertEqual((prefs.load()["caption"], prefs.load()["sources"]), ("hi", prefs.SOURCES))

    def test_bad_ones_arent_saved(self):
        for bad in ({"caption": 5}, {"caption": "x" * 1001}, {"sources": ["ftp://x"]}, {"video": {"volume": 999}}, {"posting": {}}):
            with self.subTest(bad=str(bad)[:40]), self.assertRaises(ValueError):
                prefs.save(bad)
        self.assertFalse((datasets.DATA_DIR / "shorts_prefs.json").exists())


class Server_(Folders):
    def setUp(self):
        super().setUp()
        self.srv = Server(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def send(self, path, body=None, method=None, **headers):
        req = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_address[1]}{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read(), e.headers

    def test_the_page_has_a_field_for_every_setting(self):
        page = self.send("/")[1].decode()
        self.assertEqual(sorted(re.findall(r'data-set="([\w.]+)"', page)), sorted(f"{g}.{k}" for g, s in prefs.SPEC.items() for k in s))
        state = json.loads(self.send("/api/state")[1])
        self.assertEqual({g: set(s) for g, s in state["spec"].items()}, {g: set(state["prefs"][g]) for g in state["spec"]})
        self.assertEqual((set(state["effects"]), len(state["sounds"])), (set(EFFECTS), 2))

    def test_making_a_video(self):
        code, body, _ = self.send("/api/render", {"memes": [{"file": self.files[0], "sound": self.sound["long"], "effect": "spin"}],
                                                  "caption": "x", "video": QUICK})
        lines = [json.loads(x) for x in body.splitlines()]
        self.assertEqual((code, lines[-1]["type"]), (200, "result"))
        self.assertIn({"type": "progress", "done": 30, "total": 30}, lines)
        url, size = lines[-1]["video"]["url"], lines[-1]["video"]["size"]
        code, whole, headers = self.send(url)
        self.assertEqual((code, len(whole), headers["Content-Type"], headers["Accept-Ranges"]), (200, size, "video/mp4", "bytes"))
        code, part, headers = self.send(url, Range="bytes=100-199")
        self.assertEqual((code, part, headers["Content-Range"]), (206, whole[100:200], f"bytes 100-199/{size}"))
        self.assertEqual(self.send(url, Range="bytes=100-")[1], whole[100:])
        self.assertEqual(self.send(url, Range=f"bytes={size}-")[0], 200)
        self.assertEqual(self.send(url.replace(".mp4", ".json"))[0], 404)

    def test_saved_memes(self):
        (memes.OUTPUT / "aaa.jpg").write_bytes(b"not a meme's name")
        self.assertEqual(memes.saved(), self.files[::-1])
        def listed(query=""):
            r = json.loads(self.send(f"/api/memes{query}")[1])
            return [m["file"] for m in r["memes"]], r["total"]
        self.assertEqual(listed(), (self.files[::-1], 2))
        self.assertEqual(listed(f"?before={self.files[1]}&count=5"), (self.files[:1], 2))
        self.assertEqual(listed("?only=posted"), ([], 0), "nothing was posted yet")
        log = [{"created_at": 5, "publish_at": at, "file": f} for f, at in zip(self.files, (None, 1 << 40))]
        (memes.OUTPUT / process.LOG).write_text("\n".join(map(json.dumps, log)), "utf-8")
        self.assertEqual(listed("?only=posted"), (self.files[::-1], 2))
        self.assertEqual(listed("?only=published"), (self.files[:1], 1), "the other is postponed")
        for bad in ("count=x", "only=nope"):
            self.assertEqual(self.send(f"/api/memes?{bad}")[0], 400)
        self.assertEqual(self.send(f"/output/{self.files[0]}")[0], 200)

    def test_sounds(self):
        code, body, headers = self.send(f"/sound/{self.sound['short']}")
        self.assertEqual((code, headers["Content-Type"], body[:4]), (200, "audio/wav", b"RIFF"))
        self.assertEqual(self.send("/sound/../index.json")[0], 404)
        self.assertEqual(self.send(f"/api/sound?id={self.sound['short']}", method="DELETE")[0], 400, "one's own file")
        with mock.patch.object(sounds, "refresh", return_value={"added": 0, "problems": ["x"]}) as refresh:
            r = json.loads(self.send("/api/sounds", {"sources": ["https://x/"], "count": 3})[1])
        self.assertEqual((r["type"], r["problems"], len(r["sounds"])), ("result", ["x"], 2))
        self.assertEqual(refresh.call_args.args[:3], (["https://x/"], 3, False))

    def test_making_memes(self):
        def make(names, base, donors, margin, count, status, done):
            done(n=1, file="x.jpg", image="/output/x.jpg", sources=[])
            return 1
        with mock.patch.object(process, "make", make):
            lines = [json.loads(x) for x in self.send("/api/make", {"names": ["ds"], "count": 1})[1].splitlines()]
        self.assertEqual([(x["type"], x.get("file")) for x in lines], [("meme", "x.jpg"), ("result", None)])
        self.assertEqual(json.loads(self.send("/api/make", {"names": []})[1])["type"], "error")

    def test_one_at_a_time(self):
        for lock, path in ((app.MAKING, "make"), (app.FETCHING, "sounds"), (app.RENDERING, "render")):
            with self.subTest(path=path):
                with lock:
                    self.assertIn("Already", json.loads(self.send(f"/api/{path}", {})[1])["message"])
                self.assertEqual(json.loads(self.send(f"/api/{path}", {})[1].splitlines()[-1])["type"], "error")
                self.assertFalse(lock.locked())

    def test_prefs(self):
        self.assertEqual(json.loads(self.send("/api/prefs", {"caption": "hi"})[1])["caption"], "hi")
        self.assertEqual(self.send("/api/prefs", {"caption": 1})[0], 400)


if __name__ == "__main__":
    unittest.main()
