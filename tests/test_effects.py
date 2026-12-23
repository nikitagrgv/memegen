"""The transitions between memes and their sounds (shorts/effects.py, shorts/sfx.py)."""
import random
import unittest

import numpy as np

from shorts import sfx
from shorts.effects import EFFECTS


class Effects(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(1)
        self.a, self.b = (np.repeat(np.repeat(rng.integers(0, 256, (16, 9, 3), np.uint8), 20, 0), 20, 1) for _ in range(2))

    def test_from_one_picture_to_the_other(self):
        a, b = self.a.copy(), self.b.copy()
        for name, e in EFFECTS.items():
            for seed in range(4):  # other directions, shapes...
                with self.subTest(effect=name, seed=seed):
                    draw = e.make(random.Random(seed))
                    frames = [draw(a, b, t) for t in (0, 0.01, 0.2, 0.4, 0.5, 0.6, 0.8, 0.99, 1)]
                    for f in frames:
                        self.assertEqual((f.shape, f.dtype), (a.shape, a.dtype))
                    np.testing.assert_array_equal(frames[0], a)
                    np.testing.assert_array_equal(frames[-1], b)
                    self.assertTrue(any((f != a).any() and (f != b).any() for f in frames[1:-1]), "something happens")
                    np.testing.assert_array_equal(a, self.a, "the pictures aren't changed")
                    np.testing.assert_array_equal(b, self.b)

    def test_no_jumps_at_the_ends(self):
        y, x = np.mgrid[0:320, 0:180]
        a, b = (np.uint8(np.stack((x + k, y / 2 + k, (x + y) / 3), 2)) for k in (0, 70))  # smooth, so a small move is a small change
        for name, e in EFFECTS.items():
            for seed in range(4):
                with self.subTest(effect=name, seed=seed):
                    draw = e.make(random.Random(seed))
                    for t, img in ((0.002, a), (0.998, b)):
                        self.assertLess(np.abs(draw(a, b, t).astype(int) - img).mean(), 6)

    def test_every_effect_has_a_sound(self):
        for name, e in EFFECTS.items():
            self.assertIn(e.sound, sfx.SOUNDS, name)


class Sfx(unittest.TestCase):
    def test_every_sound(self):
        for name in sfx.SOUNDS:
            for seconds in (0.01, 0.1, 0.5, 2):
                with self.subTest(sound=name, seconds=seconds):
                    s = sfx.make(name, seconds, seed=1)
                    self.assertEqual((s.shape, s.dtype), ((round(seconds * sfx.RATE),), np.float32))
                    self.assertAlmostEqual(float(np.abs(s).max()), 1, places=5)
                    self.assertLess(max(abs(s[0]), abs(s[-1])), 0.05, "no clicks")


if __name__ == "__main__":
    unittest.main()
