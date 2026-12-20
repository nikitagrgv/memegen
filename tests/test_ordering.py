"""Putting posts in order (ordering.py): the same orders as on the collector's page, and at random."""
import random
import unittest

import ordering


def post(i, likes=0, views=100, **more):
    return {"id": i, "owner_id": -1, "date": 1000 + i, "likes": likes, "comments": 0, "reposts": 0, "views": views, "rx": None, **more}


class Arrange(unittest.TestCase):
    def ids(self, posts, rng=None, **order):
        return [p["id"] for p in ordering.arrange(posts, order, rng)]

    def test_date(self):
        posts = [post(2), post(3), post(1)]
        self.assertEqual(self.ids(posts), [3, 2, 1], "newest first by default")
        self.assertEqual(self.ids(posts, desc=False), [1, 2, 3])
        self.assertEqual([p["id"] for p in posts], [2, 3, 1], "the list given stays as it was")

    def test_counts_ties_and_missing(self):
        posts = [post(1, 5), post(2, None), post(3, 9), post(4, 5), post(5, None)]
        self.assertEqual(self.ids(posts, by="likes"), [3, 4, 1, 5, 2], "equal ones newest first, no value last")
        self.assertEqual(self.ids(posts, by="likes", desc=False), [4, 1, 3, 5, 2])

    def test_ratios(self):
        posts = [post(1, 5, 100), post(2, 5, 10), post(3, 5, None), post(4, 5, 0)]
        self.assertEqual(self.ids(posts, by="likes/views"), [2, 1, 4, 3])

    def test_reactions(self):
        posts = [post(1, 5, rx={"0": 3, "1": 2}), post(2, 5), post(3, 9, rx={"1": 7}), post(4, None)]
        self.assertEqual(self.ids(posts, by="rx:1"), [3, 1, 2, 4], "no rx: no reactions, unless the likes aren't known either")

    def test_outstanding(self):
        posts = [post(i, 10) for i in range(1, 6)] + [post(6, 30)] + [post(i, 100) for i in range(7, 12)]
        self.assertEqual(self.ids(posts, by="likes")[0], 11)
        self.assertEqual(self.ids(posts, by="outstanding", n=2)[:2], [7, 8], "100 among 10, 30, 100, 100; then 100 among 30 and 100s")
        self.assertEqual(self.ids(posts, by="outstanding", n=2, desc=False)[0], 5, "10 among 10, 10, 30, 100")
        quiet = [post(1, 0), post(2, 3), post(3, 0), post(4, 0), post(5, 0)]
        self.assertEqual(self.ids(quiet, by="outstanding", n=1), [2, 3, 1, 5, 4], "3 among zeros first, 0 among zeros has no score")

    def test_random(self):
        posts = [post(i) for i in range(50)]
        a, b = self.ids(posts, random.Random(1), by="random"), self.ids(posts, random.Random(2), by="random")
        self.assertEqual(sorted(a), list(range(50)))
        self.assertNotEqual(a, b)

    def test_bad_orders(self):
        for bad in ({"by": "size"}, {"by": "likes/likes/views"}, {"by": "rx:x"}, {"by": None}, {"by": "outstanding", "metric": "date"},
                    {"n": 0}, {"n": 2000}, {"n": True}, {"n": 1.5}, {"desc": 1}, {"sort": "date"}, ["date"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ordering.check(bad)
        self.assertEqual(ordering.check(None), ordering.DEFAULT)


if __name__ == "__main__":
    unittest.main()
