"""The poster: the plan, what gets posted and when (nothing real: VK is replaced), and the key for uploading."""
import contextlib
import io
import json
import ssl
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import memes
import vk_client
import vk_post
from poster import app, process
from tests.test_bake import Base, caption, entry, post
from webui.server import Server

KEY = {"access_token": "vk1.a.SECRET", "expires": int(time.time()) + 86400, "scope": "photos"}


class PlanCheck(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(process.check_plan({}), process.Plan(10, None, 3600, False, False, False, False, 0))

    def test_bad(self):
        for bad in ({"count": 0}, {"count": 1.5}, {"count": True}, {"count": 10_000}, {"period": 10}, {"period": float("inf")},
                    {"start": "now"}, {"delay": -1}, {"delay": 4000}, {"delay": "1"}, {"info": 1}, {"fill": 1}, {"now": None}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                process.check_plan(bad)

    def test_start_and_period_dont_matter_when_posting_now(self):
        self.assertTrue(process.check_plan({"now": True, "start": 5, "period": 0}).now)


class Gaps(unittest.TestCase):
    H = 3600

    def gaps(self, *hours, soonest=0):
        """Posts at these hours, one an hour → the hours of the missing ones."""
        base = 1_800_000_000 // self.H * self.H
        found = process.gaps_in([base + round(h * self.H) for h in hours], self.H, base + soonest * self.H)
        return [round((t - base) / self.H, 2) for t in found]

    def test_deleted_posts(self):
        self.assertEqual(self.gaps(1, 2, 3, 4), [])
        self.assertEqual(self.gaps(1, 2, 4, 5, 8), [3, 6, 7])
        self.assertEqual(self.gaps(8, 1, 4, 5, 2), [3, 6, 7], "in any order")
        self.assertEqual(self.gaps(0, 24), list(range(1, 24)))
        self.assertEqual(self.gaps(5), [])
        self.assertEqual(self.gaps(), [])

    def test_about_two_periods(self):
        self.assertEqual(self.gaps(0, 1.85), [], "too short")
        self.assertEqual(self.gaps(0, 1.96), [0.98], "split evenly (in whole minutes)")
        self.assertEqual(self.gaps(0, 2.8), [1], "room for one, not two")
        self.assertEqual(self.gaps(0, 2.94), [0.98, 1.97])

    def test_none_in_the_past(self):
        self.assertEqual(self.gaps(0, 5, soonest=2.5), [3, 4])


class Run(Base):
    """A run on a small dataset; making the pictures and VK are replaced."""

    def setUp(self):
        super().setUp()
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"), caption(400, f"Ещё текст {i}"))) for i in range(1, 9)])
        self.posted, self.fail = [], []
        out = Path(self.tmp.name) / "output"
        out.mkdir()
        for p in (mock.patch.object(memes, "OUTPUT", out), mock.patch.object(memes, "create", self.create),
                  mock.patch.object(vk_post, "group_client", lambda: "group"), mock.patch.object(vk_post, "user_client", lambda: "user"),
                  mock.patch.object(vk_post, "upload_photo", lambda data, vk: f"photo1_{len(data)}/{vk}"),
                  mock.patch.object(vk_post, "post", self.post), contextlib.redirect_stdout(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def create(self, b, base, blocks, donors, margin):
        self.margin = margin
        if self.fail:
            raise self.fail.pop()
        name = f"{base}.jpg"
        recipe = {"base": {"key": b.entry(base)["key"]}, "donors": [{"key": b.entry(p)["key"]} for p, _ in donors]}
        (memes.OUTPUT / name).write_bytes(b"jpg")
        (memes.OUTPUT / f"{base}.json").write_text(json.dumps(recipe), "utf-8")
        return {"file": name, "url": f"/output/{name}", "recipe": recipe}

    def post(self, photo, text, at, vk):
        self.posted.append((photo, text, at, vk))
        return f"https://vk.ru/wall-1_{len(self.posted)}"

    def run_plan(self, files=None, **plan):
        done = []
        if files:
            process.post_made(files, process.check_plan(plan), done=lambda **p: done.append(p))
        else:
            process.run(["ds"], {}, process.check_plan(plan), done=lambda **p: done.append(p))
        return done

    def test_postponed_one_period_apart(self):
        start = int(time.time()) // 60 * 60 + 6000
        done = self.run_plan(count=3, start=start, period=1800)
        self.assertEqual([at for _, _, at, _ in self.posted], [start, start + 1800, start + 3600])
        self.assertEqual([d["publish_at"] for d in done], [start, start + 1800, start + 3600])
        self.assertEqual({(photo, text, vk) for photo, text, _, vk in self.posted}, {("photo1_3/user", "", "group")})
        self.assertEqual([d["next_start"] for d in done], [start + 1800, start + 3600, start + 5400])
        self.assertEqual(process.next_start(), start + 5400, "the next run goes on from there")
        self.assertEqual(len({d["sources"][0] for d in done}), 3, "another base each time")

    def test_gaps_are_filled_first(self):
        now = int(time.time()) // 60 * 60
        start, missing = now + 90_000, [now - 60, now + 6000, now + 9600]  # the first one's time has passed meanwhile
        with mock.patch.object(process, "gaps", return_value=missing) as gaps:
            done = self.run_plan(count=2, start=start, fill=True)
            self.assertEqual([(d["publish_at"], d["gap"]) for d in done], [(now + 6000, True), (now + 9600, True)])
            self.assertIsNone(process.next_start(), "gaps don't move it")
            gaps.assert_called_once_with(3600)
            gaps.return_value = [now + 6000]
            done = self.run_plan(count=3, start=start, fill=True)
            self.assertEqual([(d["publish_at"], d["gap"]) for d in done],
                             [(now + 6000, True), (start, False), (start + 3600, False)])
            self.assertEqual(process.next_start(), start + 7200)
            gaps.reset_mock()
            self.run_plan(count=1, start=start)
            self.run_plan(count=1, now=True, fill=True)
            gaps.assert_not_called()

    def test_gaps_from_vk(self):
        first = int(time.time()) // 3600 * 3600 + 3 * 3600
        walls = {"postponed": [first, first + 7200], None: [5, first - 4 * 3600]}  # published: a pinned post, the last one
        vk = mock.Mock(call=lambda method, filter=None, **p: {"count": len(walls[filter]), "items": [{"date": d} for d in walls[filter]]})
        with mock.patch.object(vk_post, "user_client", lambda: vk):
            self.assertEqual(process.gaps(3600)[-2:], [first - 3600, first + 3600])
            walls[None] = []
            self.assertEqual(process.gaps(3600), [first + 3600], "nothing published yet")
            walls["postponed"] = []
            self.assertEqual(process.gaps(3600), [])

    def test_margin(self):
        self.run_plan(count=1, dry=True)
        self.assertEqual(self.margin, {"margin_px": 2, "margin_image": 0, "margin_block": 0})
        process.run(["ds"], {}, process.Plan(count=1, dry=True), {"margin_block": 5})
        self.assertEqual(self.margin["margin_block"], 5)
        with self.assertRaises(ValueError):
            process.run(["ds"], {}, process.Plan(count=1, dry=True), {"margin_px": -5})

    def test_starting_now_is_still_postponed(self):
        for start in (None, time.time() - 5000):  # a time that has passed is now too
            self.posted.clear()
            now = time.time()
            self.run_plan(count=3, period=60, start=start)
            times = [at for _, _, at, _ in self.posted]
            self.assertTrue(now + process.LEAD - 1 <= times[0] <= now + process.LEAD + 62, times)
            self.assertEqual([t % 60 for t in times], [0, 0, 0])
            self.assertEqual([b - a for a, b in zip(times, times[1:])], [60, 60])

    def test_delay_between_posts(self):
        times, heard, post = [], [], self.post
        def timed(*args):
            times.append(time.monotonic())
            return post(*args)
        with mock.patch.object(vk_post, "post", timed), mock.patch.object(process, "_last_post", -float("inf")):
            started = time.monotonic()
            files = [d["file"] for d in self.run_plan(count=3, dry=True, delay=5)]
            process.post_made(files[:2], process.Plan(now=True, delay=0.3), status=heard.append)
            process.post_made(files[2:], process.Plan(delay=0.3))  # another run, as from a card's button
            self.assertLess(times[0] - started, 0.25, "no wait before the first one, nor in a dry run")
            self.assertTrue(all(b - a >= 0.29 for a, b in zip(times, times[1:])), times)
            self.assertEqual([h for h in heard if "Waiting" in h], ["Waiting 1 s before the next post…"])

    def test_next_start_that_has_passed(self):
        process._state_file().write_text(json.dumps({"next_start": int(time.time()) - 5}), "utf-8")
        self.assertIsNone(process.next_start())

    def test_shown_memes_are_posted_as_they_are(self):
        shown = self.run_plan(count=3, dry=True)
        files = [shown[2]["file"], shown[0]["file"]]  # one was taken off
        start = int(time.time()) // 60 * 60 + 6000
        with mock.patch.object(memes, "create", side_effect=AssertionError("nothing new is made")):
            done = self.run_plan(files, start=start, info=True)
            self.run_plan([shown[1]["file"]], now=True)
        self.assertEqual([d["file"] for d in done], files)
        self.assertEqual([d["sources"] for d in done], [shown[2]["sources"], shown[0]["sources"]])
        self.assertEqual([(t, at) for _, t, at, _ in self.posted], [("\n".join(shown[2]["sources"]), start),
                                                                   ("\n".join(shown[0]["sources"]), start + 3600), ("", None)])
        self.assertEqual(process.next_start(), start + 7200, "posting right away doesn't move it")

    def test_only_memes_from_output_are_posted(self):
        good = self.run_plan(count=1, dry=True)[0]["file"]
        for bad in ([], "x.jpg", ["gone.jpg"], ["../secret/x.jpg"], [good, "gone.jpg"], [good.replace(".jpg", ".json")], [5]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                process.post_made(bad, process.Plan())
        self.assertEqual(self.posted, [])

    def test_last_postponed_asks_vk(self):
        pages = {0: {"count": 101, "items": [{"date": 50 + i} for i in range(100)]}, 100: {"count": 101, "items": [{"date": 7}]}}
        vk = mock.Mock(call=lambda method, **p: pages[p["offset"]])
        with mock.patch.object(vk_post, "user_client", lambda: vk):
            self.assertEqual(process.last_postponed(), 149)
            pages[0] = {"count": 0, "items": []}
            self.assertIsNone(process.last_postponed())

    def test_right_away(self):
        done = self.run_plan(count=2, now=True)
        self.assertEqual([at for _, _, at, _ in self.posted], [None, None])
        self.assertEqual(len(done), 2)
        self.assertIsNone(process.next_start())

    def test_info_links_the_base_then_the_donors(self):
        (d,) = self.run_plan(count=1, now=True, info=True)
        links = self.posted[0][1].split("\n")
        self.assertEqual(links, d["sources"])
        self.assertEqual(len(links), 3)
        logged = json.loads((memes.OUTPUT / process.LOG).read_text("utf-8"))
        self.assertEqual(links, [f"https://vk.com/wall{k}" for k in [logged["base"]] + logged["donors"]])

    def test_dry_run_posts_nothing(self):
        with mock.patch.object(vk_post, "user_client", side_effect=AssertionError("no key needed")):
            done = self.run_plan(count=2, dry=True)
        self.assertEqual((len(done), self.posted, [d["url"] for d in done]), (2, [], [None, None]))
        self.assertFalse((memes.OUTPUT / process.LOG).exists())

    def test_a_meme_that_cant_be_made_is_replaced(self):
        self.fail = [urllib.error.URLError("gone"), ValueError("not an image")]
        self.assertEqual(len(self.run_plan(count=2, now=True)), 2)
        self.fail = [ValueError("x")] * process.TRIES
        with self.assertRaises(ValueError):
            self.run_plan(count=1, now=True)

    def test_vk_refusing_ends_the_run(self):
        done, answers = [], iter(["https://vk.ru/wall-1_1", vk_client.VKError(214, "too many posts")])
        with mock.patch.object(vk_post, "post", side_effect=answers), self.assertRaises(vk_client.VKError):
            process.run(["ds"], {}, process.Plan(count=5), done=lambda **p: done.append(p))
        self.assertEqual(len(done), 1)


class Server_(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "user_token.json"
        self.out = io.StringIO()
        for p in (mock.patch.object(vk_post, "USER_KEY_FILE", self.file), contextlib.redirect_stdout(self.out),
                  contextlib.redirect_stderr(self.out)):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.srv = Server(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def send(self, path, body=None, ctype="application/json"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_address[1]}{path}",
                                     data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode(), r.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode(), e.headers

    def test_key_is_tried_saved_and_never_shown(self):
        with mock.patch.object(vk_client.VK, "call", return_value={"upload_url": "https://x"}) as call:
            code, body, _ = self.send("/api/token", KEY)
        self.assertEqual((code, json.loads(body)), (200, {"error": None, "key": {"valid": True, "expires": KEY["expires"]}}))
        call.assert_called_once_with("photos.getWallUploadServer", group_id=vk_post.GROUP_ID)
        self.assertEqual(json.loads(self.file.read_text("utf-8")), KEY)
        state = self.send("/api/state")[1]
        self.assertTrue(json.loads(state)["key"]["valid"])
        self.assertNotIn("SECRET", body + state + self.out.getvalue())

    def test_a_key_that_cant_upload_doesnt_replace_the_saved_one(self):
        self.file.write_text(json.dumps({**KEY, "access_token": "good"}), "utf-8")
        with mock.patch.object(vk_client.VK, "call", side_effect=vk_client.VKError(15, "no access")):
            body = json.loads(self.send("/api/token", KEY)[1])
        self.assertIn("no access", body["error"])
        self.assertTrue(body["key"]["valid"])
        self.assertEqual(json.loads(self.file.read_text("utf-8"))["access_token"], "good")

    def test_bad_requests(self):
        self.assertEqual(self.send("/api/token", {"access_token": ""})[0], 400)
        self.assertEqual(self.send("/api/token", {**KEY, "expires": "soon"})[0], 400)
        self.assertEqual(self.send("/api/token", KEY, ctype="text/plain")[0], 415, "what another website could send")
        self.assertFalse(self.file.exists())

    def test_gaps(self):
        with mock.patch.object(process, "gaps", lambda period: [period]):
            self.assertEqual(json.loads(self.send("/api/gaps?period=7200")[1]), {"gaps": [7200]})
            self.assertEqual([self.send(f"/api/gaps{q}")[0] for q in ("", "?period=x", "?period=5")], [400] * 3)
        with mock.patch.object(process, "gaps", side_effect=vk_client.VKError(5, "no")):
            self.assertEqual(self.send("/api/gaps?period=7200")[0], 502)

    def test_expired_key(self):
        self.file.write_text(json.dumps({**KEY, "expires": 1}), "utf-8")
        self.assertIsNone(vk_post.user_key())
        with self.assertRaises(vk_client.VKError):
            vk_post.user_client()

    def test_only_vk_may_frame_the_page(self):
        code, _, headers = self.send("/")
        self.assertEqual(code, 200)
        self.assertIn("frame-ancestors 'self' https://vk.com", headers["Content-Security-Policy"])

    def test_a_refused_certificate_is_no_traceback(self):
        srv = app.PosterServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(srv.server_close)
        for error, shown in ((ssl.SSLError("certificate unknown"), False), (KeyError("a bug"), True)):
            for _ in range(2):
                try:
                    raise error
                except Exception:
                    srv.handle_error(None, ("127.0.0.1", 1))
            self.assertEqual("Traceback" in self.out.getvalue(), shown)
        self.assertEqual(self.out.getvalue().count("accept the certificate"), 1)

    def test_one_run_at_a_time(self):
        with app.RUNNING:
            self.assertIn("Already", json.loads(self.send("/api/run", {"names": ["ds"]})[1])["message"])
        self.assertEqual(json.loads(self.send("/api/run", {"names": []})[1])["type"], "error")
        self.assertFalse(app.RUNNING.locked())


if __name__ == "__main__":
    unittest.main()
