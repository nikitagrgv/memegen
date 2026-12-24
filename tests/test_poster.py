"""The poster: what memes it makes, what gets posted and when (nothing real: VK is replaced), its settings, and the key for uploading."""
import contextlib
import io
import json
import re
import ssl
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import bake
import blacklist
import datasets
import memes
import vk_client
import vk_post
from poster import app, prefs, process
from tests.test_bake import Base, caption, entry, post
from webui.server import Server

KEY = {"access_token": "vk1.a.SECRET", "expires": int(time.time()) + 86400, "scope": "photos"}


class PlanCheck(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(process.check_plan({}), process.Plan(None, 3600, False, False, False))

    def test_bad(self):
        for bad in ({"period": 10}, {"period": float("inf")}, {"start": "now"}, {"info": 1}, {"fill": 1}, {"now": None}, []):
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
    """Making memes of a small dataset and posting them; making the pictures and VK are replaced."""

    def setUp(self):
        super().setUp()
        self.dataset("ds", [(post(i), entry(caption(100, f"Текст номер {i}"), caption(400, f"Ещё текст {i}"))) for i in range(1, 9)])
        self.posted, self.fail, self.made = [], [], []
        out = Path(self.tmp.name) / "output"
        out.mkdir()
        for p in (mock.patch.object(memes, "OUTPUT", out), mock.patch.object(memes, "create", self.create),
                  mock.patch.object(vk_post, "group_client", lambda: "group"), mock.patch.object(vk_post, "user_client", lambda: "user"),
                  mock.patch.object(vk_post, "upload_photo", lambda data, vk: f"photo1_{len(data)}/{vk}"),
                  mock.patch.object(vk_post, "post", self.post), contextlib.redirect_stdout(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def create(self, b, base, blocks, donors, margin, pool):
        self.margin = margin
        self.made.append((b, base, pool, donors))
        if self.fail:
            raise self.fail.pop()
        name = f"{base}.jpg"
        recipe = {"base": {"key": b.entry(base)["key"]}, "donors": [{"key": pool.entry(p)["key"]} for p, _ in donors]}
        (memes.OUTPUT / name).write_bytes(b"jpg")
        (memes.OUTPUT / f"{base}.json").write_text(json.dumps(recipe), "utf-8")
        return {"file": name, "url": f"/output/{name}", "recipe": recipe}

    def post(self, photo, text, at, vk):
        self.posted.append((photo, text, at, vk))
        return f"https://vk.ru/wall-1_{len(self.posted)}"

    def make(self, count=1, base=None, donors=None, margin=None):
        done = []
        process.make(["ds"], base, donors, margin, count, done=lambda **m: done.append(m))
        return done

    def post_all(self, memes, start=None, **plan):
        """Post them one after another as the page's queue does: each starts where the one before it left off."""
        done = []
        for m in memes:
            done.append(process.post(m["file"], process.check_plan({**plan, "start": start})))
            if not done[-1]["gap"]:
                start = done[-1]["next_start"]
        return done

    def test_making_posts_nothing(self):
        with mock.patch.object(vk_post, "user_client", side_effect=AssertionError("no key needed")):
            made = self.make(3)
        self.assertEqual([m["n"] for m in made], [1, 2, 3])
        self.assertEqual(made[0]["image"], f"/output/{made[0]['file']}")
        self.assertEqual(len({m["sources"][0] for m in made}), 3, "another base each time")
        self.assertEqual(self.posted, [])
        self.assertFalse((memes.OUTPUT / process.LOG).exists())

    def test_base_and_donors_have_their_own_options(self):
        self.dataset("ds", [(post(i), entry(*[caption(150 * k, f"Текст {k} поста {i}") for k in range(1, 2 + i % 3)])) for i in range(1, 10)])
        self.make(6, {"max_blocks": 1}, {"min_blocks": 3})
        for b, base, pool, donors in self.made:
            self.assertEqual(b.block_count(base), 1)
            self.assertEqual([pool.block_count(p) for p, _ in donors], [3])
        self.made.clear()
        self.make(1, {"max_blocks": 3}, {"max_blocks": 3})
        self.assertIs(self.made[0][0], self.made[0][2], "the same options, the same bake")
        for base, donors, why in (({"max_chars": 0}, {}, "^Base: Max characters"), ({}, {"min_blocks": 4, "max_blocks": 2}, "^Text donors: Min text"),
                                  ({}, {"min_chars": 500, "max_chars": 900}, "^Text donors: No post")):
            with self.assertRaisesRegex(ValueError, why):
                self.make(1, base, donors)

    def test_blacklisted_as_a_base_are_only_donors(self):
        for i in range(1, 7):  # of 8
            blacklist.add(f"-1_{i}", "base")
        made = self.make(10)  # more than there are bases: those repeat, still no banned ones
        self.assertEqual({m["sources"][0] for m in made}, {"https://vk.com/wall-1_7", "https://vk.com/wall-1_8"})
        self.assertEqual(len({m["sources"][0] for m in made[:2]}), 2, "another base while there are such")
        self.assertTrue({s for m in made for s in m["sources"][1:]} & {f"https://vk.com/wall-1_{i}" for i in range(1, 7)})
        blacklist.add("-1_7", "base")
        blacklist.add("-1_8", "base")
        with self.assertRaisesRegex(ValueError, "blacklisted as a base"):
            self.make()

    def test_blacklisted_as_a_donor_are_only_bases(self):
        for i in range(1, 7):  # of 8; the donors are of another bake, with other numbers
            blacklist.add(f"-1_{i}", "donor")
        made = self.make(16, donors={"max_chars": 60})
        self.assertNotEqual(self.made[0][0].key, self.made[0][2].key)
        self.assertEqual({s for m in made for s in m["sources"][1:]}, {"https://vk.com/wall-1_7", "https://vk.com/wall-1_8"})
        self.assertEqual({m["sources"][0] for m in made}, {f"https://vk.com/wall-1_{i}" for i in range(1, 9)})
        blacklist.add("-1_7", "donor")
        blacklist.add("-1_8", "donor")
        with self.assertRaisesRegex(ValueError, "blacklisted as a donor"):
            self.make()

    def test_bad_count(self):
        for count in (0, 1.5, True, 10_000, None):
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.make(count)

    def test_postponed_one_period_apart(self):
        start = int(time.time()) // 60 * 60 + 6000
        done = self.post_all(self.make(3), start, period=1800)
        self.assertEqual([at for _, _, at, _ in self.posted], [start, start + 1800, start + 3600])
        self.assertEqual([d["publish_at"] for d in done], [start, start + 1800, start + 3600])
        self.assertEqual({(photo, text, vk) for photo, text, _, vk in self.posted}, {("photo1_3/user", "", "group")})
        self.assertEqual([d["next_start"] for d in done], [start + 1800, start + 3600, start + 5400])
        self.assertEqual(process.next_start(), start + 5400, "the next one goes on from there")
        self.assertAlmostEqual(process.last_post, time.time(), delta=5)

    def test_gaps_are_filled_first(self):
        now = int(time.time()) // 60 * 60
        start, missing = now + 90_000, [now - 60, now + 6000, now + 9600]  # the first one's time has passed meanwhile
        made = self.make(4)
        with mock.patch.object(process, "gaps", return_value=missing) as gaps:
            (d,) = self.post_all(made[:1], start, fill=True)
            self.assertEqual((d["publish_at"], d["gap"], d["next_start"]), (now + 6000, True, None))
            self.assertIsNone(process.next_start(), "gaps don't move it")
            gaps.assert_called_once_with(3600)
            gaps.return_value = [now - 60]
            self.assertEqual([(d["publish_at"], d["gap"]) for d in self.post_all(made[1:3], start, fill=True)],
                             [(start, False), (start + 3600, False)])
            self.assertEqual(process.next_start(), start + 7200)
            gaps.reset_mock()
            self.post_all(made[3:], start)
            self.post_all(made[3:], now=True, fill=True)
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
        self.make()
        self.assertEqual(self.margin, {"margin_px": 2, "margin_image": 0, "margin_block": 0})
        self.make(margin={"margin_block": 5})
        self.assertEqual(self.margin["margin_block"], 5)
        with self.assertRaises(ValueError):
            self.make(margin={"margin_px": -5})

    def test_starting_now_is_still_postponed(self):
        for start in (None, time.time() - 5000):  # a time that has passed is now too
            self.posted.clear()
            now = time.time()
            self.post_all(self.make(3), start, period=60)
            times = [at for _, _, at, _ in self.posted]
            self.assertTrue(now + process.LEAD - 1 <= times[0] <= now + process.LEAD + 62, times)
            self.assertEqual([t % 60 for t in times], [0, 0, 0])
            self.assertEqual([b - a for a, b in zip(times, times[1:])], [60, 60])

    def test_next_start_that_has_passed(self):
        process._state_file().write_text(json.dumps({"next_start": int(time.time()) - 5}), "utf-8")
        self.assertIsNone(process.next_start())

    def test_only_memes_from_output_are_posted(self):
        good = self.make()[0]["file"]
        for bad in ("gone.jpg", "../secret/x.jpg", good.replace(".jpg", ".json"), "", 5, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                process.post(bad, process.Plan())
        self.assertEqual(self.posted, [])

    def test_memes_made_before(self):
        names = [f"2026122{i}-101500--1_{i}.jpg" for i in range(5)]
        for i, name in enumerate(names):
            (memes.OUTPUT / name).write_bytes(b"jpg")
            (memes.OUTPUT / name).with_suffix(".json").write_text(json.dumps({"base": {"key": f"-1_{i}"}, "donors": [{"key": "-2_7"}]}), "utf-8")
        start = int(time.time()) // 60 * 60 + 6000
        self.post_all([{"file": names[1]}], start)
        self.post_all([{"file": names[3]}], now=True)
        with open(memes.OUTPUT / process.LOG, "a", encoding="utf-8") as f:
            f.write('{"broken\n[]\n')
        r = process.saved(10)
        self.assertEqual(([m["file"] for m in r["memes"]], r["total"]), (names[::-1], 5), "the newest first")
        self.assertEqual(r["memes"][0]["sources"], ["https://vk.com/wall-1_4", "https://vk.com/wall-2_7"])
        self.assertEqual([m["posted"] and m["posted"]["publish_at"] for m in r["memes"]], [None, None, None, start, None])
        self.assertEqual([bool(m["posted"]) for m in r["memes"]], [False, True, False, True, False])
        r = process.saved(2, only="unposted")
        self.assertEqual(([m["file"] for m in r["memes"]], r["total"]), ([names[4], names[2]], 3))
        self.assertEqual([m["file"] for m in process.saved(2, before=names[2], only="unposted")["memes"]], [names[0]], "goes on from there")
        listed = lambda only: [m["file"] for m in process.saved(10, only=only)["memes"]]
        self.assertEqual(listed("posted"), [names[3], names[1]])
        self.assertEqual(listed("published"), [names[3]], "the other is postponed")
        with mock.patch.object(process.time, "time", return_value=start):
            self.assertEqual(listed("published"), [names[3], names[1]], "its time has come")
        with self.assertRaises(ValueError):
            process.saved(10, only="nope")
        (memes.OUTPUT / names[4]).with_suffix(".json").unlink()
        self.assertEqual(process.saved(1)["memes"][0]["sources"], [])

    def test_last_postponed_asks_vk(self):
        pages = {0: {"count": 101, "items": [{"date": 50 + i} for i in range(100)]}, 100: {"count": 101, "items": [{"date": 7}]}}
        vk = mock.Mock(call=lambda method, **p: pages[p["offset"]])
        with mock.patch.object(vk_post, "user_client", lambda: vk):
            self.assertEqual(process.last_postponed(), 149)
            pages[0] = {"count": 0, "items": []}
            self.assertIsNone(process.last_postponed())

    def test_right_away(self):
        start = int(time.time()) // 60 * 60 + 6000
        self.post_all(self.make(), start)
        done = self.post_all(self.make(2), now=True)
        self.assertEqual([at for _, _, at, _ in self.posted], [start, None, None])
        self.assertEqual([d["publish_at"] for d in done], [None, None])
        self.assertEqual(process.next_start(), start + 3600, "posting right away doesn't move it")

    def test_info_links_the_base_then_the_donors(self):
        made = self.make()
        self.post_all(made, now=True, info=True)
        links = self.posted[0][1].split("\n")
        self.assertEqual(links, made[0]["sources"])
        self.assertEqual(len(links), 3)
        logged = json.loads((memes.OUTPUT / process.LOG).read_text("utf-8"))
        self.assertEqual(links, [f"https://vk.com/wall{k}" for k in [logged["base"]] + logged["donors"]])

    def test_a_meme_that_cant_be_made_is_replaced(self):
        self.fail = [urllib.error.URLError("gone"), ValueError("not an image")]
        self.assertEqual(len(self.make(2)), 2)
        self.fail = [ValueError("x")] * process.TRIES
        with self.assertRaises(ValueError):
            self.make()

    def test_vk_refusing_leaves_the_start_as_it_was(self):
        made, start = self.make(), int(time.time()) + 6000
        with mock.patch.object(vk_post, "post", side_effect=vk_client.VKError(214, "too many posts")), self.assertRaises(vk_client.VKError):
            self.post_all(made, start)
        self.assertIsNone(process.next_start())
        self.assertFalse((memes.OUTPUT / process.LOG).exists())


class Prefs(Base):
    def setUp(self):
        super().setUp()
        self.file = datasets.DATA_DIR / "poster_prefs.json"

    def test_defaults(self):
        p = prefs.load()
        limits = {"min_area": 0.2, "max_area": 80, "min_chars": 3, "max_chars": 40, "min_blocks": 1, "max_blocks": 3}
        self.assertEqual(p["base"], limits)
        self.assertEqual(p["donors"], {**limits, "max_blocks": 4})
        self.assertEqual(p["margin"]["margin_px"], 2)
        self.assertEqual((p["posting"]["period"], p["posting"]["fill"]), (0.25, True))
        self.assertEqual(p["unticked"], [])

    def test_every_bake_option_is_there(self):
        for role in ("base", "donors"):
            options = {**prefs.load()["both"], **prefs.load()[role]}
            self.assertEqual(set(options), set(bake.OPTIONS))
            self.assertEqual(bake.check_options(options), options)

    def test_saved_and_loaded(self):
        p = prefs.load()
        p["base"]["max_blocks"], p["donors"]["max_blocks"], p["posting"]["fill"], p["unticked"] = 2, 7, False, ["Мемы"]
        self.assertEqual(prefs.save(p), p)
        self.assertEqual(prefs.load(), p)
        self.assertEqual(json.loads(self.file.read_text("utf-8")), {"unticked": ["Мемы"], "base": {"max_blocks": 2}, "donors": {"max_blocks": 7},
                         "both": {}, "margin": {}, "posting": {"fill": False}}, "defaults aren't pinned")

    def test_bad_ones_arent_saved(self):
        prefs.save({"posting": {"count": 5}})
        for bad in ([], {"nope": {}}, {"base": 5}, {"base": {"nope": 1}}, {"base": {"max_blocks": 0}}, {"posting": {"fill": 1}},
                    {"posting": {"period": float("nan")}}, {"unticked": "ds"}, {"unticked": [1]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                prefs.save(bad)
        self.assertEqual(prefs.load()["posting"]["count"], 5)

    def test_a_broken_file_gives_defaults(self):
        datasets.DATA_DIR.mkdir(exist_ok=True)
        default = prefs.load()
        for text in ("", "[]", '{"base": 1, "unticked": {}}', '{"base": {"max_blocks": -1, "junk": 1}, "junk": 2}'):
            self.file.write_text(text, "utf-8")
            self.assertEqual(prefs.load(), default)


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

    def test_memes_made_before(self):
        with mock.patch.object(process, "saved", lambda *a: {"asked": a}):
            self.assertEqual(json.loads(self.send("/api/memes")[1])["asked"], [60, None, "all"])
            self.assertEqual(json.loads(self.send("/api/memes?count=5&before=x.jpg&unposted=1")[1])["asked"], [5, "x.jpg", "unposted"])
            self.assertEqual(self.send("/api/memes?count=x")[0], 400)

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

    def test_prefs(self):
        with mock.patch.object(datasets, "DATA_DIR", Path(self.tmp.name)):
            self.assertEqual(self.send("/api/prefs", {"posting": {"count": 3}})[0], 200)
            self.assertEqual(self.send("/api/prefs", {"posting": {"count": -3}})[0], 400)
            state = json.loads(self.send("/api/state")[1])
        self.assertEqual(state["prefs"]["posting"]["count"], 3)
        self.assertEqual({g: set(s) for g, s in state["spec"].items()}, {g: set(state["prefs"][g]) for g in state["spec"]})

    def test_the_page_has_a_field_for_every_setting(self):
        page = self.send("/")[1]
        self.assertEqual(sorted(re.findall(r'data-set="([\w.]+)"', page)), sorted(f"{g}.{k}" for g, s in prefs.SPEC.items() for k in s))

    def test_posting_while_memes_are_being_made(self):
        with app.MAKING, mock.patch.object(process, "post", lambda file, plan: {"file": file, "now": plan.now}):
            self.assertIn("Already", json.loads(self.send("/api/make", {"names": ["ds"]})[1])["message"])
            self.assertEqual(json.loads(self.send("/api/post", {"file": "x.jpg", "plan": {"now": True}})[1]), {"file": "x.jpg", "now": True})
        self.assertEqual(json.loads(self.send("/api/make", {"names": []})[1])["type"], "error")
        self.assertFalse(app.MAKING.locked())

    def test_posting_errors(self):
        self.assertEqual(self.send("/api/post", {"file": "../x.jpg"})[0], 400)
        self.assertEqual(self.send("/api/post", {"file": "x.jpg", "plan": {"period": 1}})[0], 400)
        with mock.patch.object(process, "post", side_effect=vk_client.VKError(214, "too many posts")):
            code, body, _ = self.send("/api/post", {"file": "x.jpg"})
        self.assertEqual(code, 502)
        self.assertIn("too many posts", json.loads(body)["error"])
        self.assertFalse(app.POSTING.locked())


if __name__ == "__main__":
    unittest.main()
