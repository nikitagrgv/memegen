"""Making a meme from synthetic images (compose.py)."""
import time
import unittest

import numpy as np

import compose

GRAY, WHITE, BLACK, RED = (120, 120, 120), (255, 255, 255), (0, 0, 0), (0, 0, 255)


def base_image():
    """Gray picture, a white caption bar at the bottom with black "text" in it."""
    img = np.full((400, 600, 3), GRAY, np.uint8)
    img[300:380, 50:550] = WHITE
    img[320:360, 100:500] = BLACK
    entry = {"w": 600, "h": 400, "lines": [{"box": [100, 320, 500, 360]}],
             "blocks": [{"box": [100, 320, 500, 360], "lines": [0]}]}
    return img, entry


def donor_image():
    """A red "text" block on a noisy photo."""
    img = np.random.default_rng(1).integers(0, 255, (300, 300, 3), np.uint8)
    img[100:150, 50:250] = RED
    entry = {"w": 300, "h": 300, "lines": [{"box": [50, 100, 250, 150]}],
             "blocks": [{"box": [50, 100, 250, 150], "lines": [0]}]}
    return img, entry


class MakeMeme(unittest.TestCase):
    def test_base_text_is_replaced_by_the_donor_text(self):
        base, base_entry = base_image()
        donor, donor_entry = donor_image()
        out = compose.make_meme(base, base_entry, [0], [(donor, donor_entry, 0)])
        self.assertEqual(out.shape, base.shape)
        self.assertTrue((out[340, 300] == RED).all(), "donor text in the middle of the base block")
        self.assertFalse((out[300:380, 50:550] == BLACK).all(axis=2).any(), "no base text left")
        self.assertTrue((out[:290] == base[:290]).all(), "the picture above the caption is untouched")
        self.assertTrue((base[320:360, 100:500] == BLACK).all(), "the input image is not changed")

    def test_flat_background_is_filled_with_its_color(self):
        base, entry = base_image()
        compose.erase(base, entry, 0)
        self.assertTrue((base[300:380, 50:550] == WHITE).all())

    def test_text_on_a_photo_is_inpainted(self):
        img, entry = donor_image()
        compose.erase(img, entry, 0)
        self.assertLess((img[100:150, 50:250] == RED).all(axis=2).mean(), 0.05)

    def test_pasted_text_keeps_its_proportions(self):
        out = np.zeros((400, 400, 3), np.uint8)
        piece = np.full((50, 200, 3), 255, np.uint8)  # 4:1
        compose.paste(out, piece, [100, 100, 300, 300])  # a square box: fits by width
        ys, xs = np.nonzero(out[:, :, 0])
        w, h = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        self.assertAlmostEqual(w / h, 4, delta=0.1)
        self.assertAlmostEqual((xs.min() + xs.max()) / 2, 200, delta=1)  # centered on the box
        self.assertAlmostEqual((ys.min() + ys.max()) / 2, 200, delta=1)

    def test_big_text_on_a_photo_is_erased_fast(self):
        # a 1400×300 caption of 150 px letters over a photo: full-size inpainting took ~100 s on such
        img = np.random.default_rng(2).integers(0, 255, (1000, 1600, 3), np.uint8)
        lines = [{"box": [100, 600, 1500, 750]}, {"box": [200, 750, 1400, 900]}]
        entry = {"w": 1600, "h": 1000, "lines": lines, "blocks": [{"box": [100, 600, 1500, 900], "lines": [0, 1]}]}
        t = time.perf_counter()
        compose.erase(img, entry, 0)
        self.assertLess(time.perf_counter() - t, 2.0)

    def test_margin_is_the_sum_of_its_parts(self):
        img, entry = donor_image()  # 300×300, the block 200×50 at 50, 100
        size = lambda **m: compose.cut(img, entry, 0, compose.check_margin(m)).shape[:2]
        self.assertEqual(size(), (54, 204), "2 px by default")
        self.assertEqual(size(margin_px=0), (50, 200), "just the text")
        self.assertEqual(size(margin_px=0, margin_image=1), (56, 206), "3 px")
        self.assertEqual(size(margin_px=0, margin_block=10), (60, 210), "5 px: of the block's height")
        self.assertEqual(size(margin_px=2, margin_image=1, margin_block=10), (70, 220))
        self.assertEqual(size(margin_px=1000), (300, 300), "not beyond the image")

    def test_bad_margin(self):
        self.assertEqual(compose.check_margin(None), {"margin_px": 2, "margin_image": 0, "margin_block": 0})
        for bad in ({"margin_px": -1}, {"margin_image": 101}, {"margin_block": "5"}, {"margin_px": True},
                    {"margin_px": float("nan")}, {"px": 1}, [2]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compose.check_margin(bad)

    def test_needs_one_donor_per_block(self):
        base, entry = base_image()
        with self.assertRaises(ValueError):
            compose.make_meme(base, entry, [0], [])


if __name__ == "__main__":
    unittest.main()
