"""Fetching only a period of a wall (vk_client.fetch_all_posts), against a fake VK API."""
import threading
import unittest

from vk_client import PAGE, fetch_all_posts

DAY = 86400
START = 1_600_000_000


class FakeVK:
    """A wall of `n` posts, one per day, newest first, with an old post pinned on top."""

    def __init__(self, n: int, pinned_date: int | None = START + 5 * DAY):
        posts = [{"id": i + 1, "owner_id": -1, "date": START + i * DAY, "likes": {"count": 1}} for i in range(n)]
        self.wall = sorted(posts, key=lambda p: -p["date"])
        if pinned_date is not None:
            self.wall.insert(0, {"id": 10_000, "owner_id": -1, "date": pinned_date, "is_pinned": 1, "likes": {"count": 1}})
        self.calls = 0
        self._lock = threading.Lock()

    def call(self, method, **params):
        assert method == "wall.get", method
        with self._lock:
            self.calls += 1
        o = params["offset"]
        return {"count": len(self.wall), "items": self.wall[o:o + params["count"]]}

    def ids(self, since=None, until=None):
        return {p["id"] for p in self.wall if (since is None or p["date"] >= since) and (until is None or p["date"] < until)}


def fetched(vk, **period):
    return {p["id"] for p in fetch_all_posts(vk, {"owner_id": -1}, **period)["posts"]}


class Period(unittest.TestCase):
    def test_whole_wall(self):
        vk = FakeVK(1234)
        self.assertEqual(fetched(vk), vk.ids())
        self.assertEqual(vk.calls, 13)

    def test_since_and_until(self):
        vk = FakeVK(5000)
        since, until = START + 2000 * DAY, START + 2250 * DAY
        self.assertEqual(fetched(vk, since=since, until=until), vk.ids(since, until))
        self.assertLess(vk.calls, 20, "binary search + the period's pages, not the whole wall (51 pages)")

    def test_only_since(self):
        vk = FakeVK(5000)
        since = START + 4800 * DAY
        self.assertEqual(fetched(vk, since=since), vk.ids(since))
        self.assertLess(vk.calls, 12)

    def test_only_until(self):
        vk = FakeVK(3000)
        until = START + 150 * DAY
        self.assertEqual(fetched(vk, until=until), vk.ids(until=until))

    def test_pinned_post_inside_the_period_is_kept(self):
        vk = FakeVK(3000, pinned_date=START + 10 * DAY)
        got = fetched(vk, since=START, until=START + 20 * DAY)
        self.assertIn(10_000, got)
        self.assertEqual(got, vk.ids(START, START + 20 * DAY))

    def test_period_without_posts(self):
        vk = FakeVK(500)
        self.assertEqual(fetched(vk, since=START + 1000 * DAY, until=START + 1100 * DAY), set())
        self.assertEqual(fetched(vk, until=START - DAY), set())

    def test_page_boundaries(self):
        for n in (1, PAGE - 1, PAGE, PAGE + 1, 3 * PAGE):
            vk = FakeVK(n, pinned_date=None)
            for since, until in ((START, START + DAY), (START + (n // 2) * DAY, None), (None, START + (n - 1) * DAY)):
                with self.subTest(n=n, since=since, until=until):
                    self.assertEqual(fetched(vk, since=since, until=until), vk.ids(since, until))

    def test_progress_ends_full(self):
        vk, seen = FakeVK(800), []
        fetch_all_posts(vk, {"owner_id": -1}, since=START + 100 * DAY, progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(seen[-1][0], seen[-1][1])


if __name__ == "__main__":
    unittest.main()
