"""Fitting the detector's loose boxes to the letters (annotator/tighten.py), on drawn "letters"."""
import unittest

import cv2
import numpy as np

from annotator.detect import fit_boxes
from annotator.tighten import tighten

WHITE, BLACK = (255, 255, 255), (0, 0, 0)
TEXT = [60, 50, 338, 90]   # what letters() fills
LOOSE = [50, 42, 348, 98]  # what the detector would say


def letters(img, box=TEXT, color=BLACK, outline=None):
    """"Letters": upright strokes 8 px wide, 20 px apart, as high as the box."""
    x0, y0, x1, y1 = box
    for grow, c in ((3, outline), (0, color)):
        for x in range(x0, x1 - 7, 18) if c else ():
            img[y0 - grow:y1 + grow, x - grow:x + 8 + grow] = c
    return img


def page(color=WHITE):
    return np.full((140, 400, 3), color, np.uint8)


def photo():
    """Colored blotches."""
    blotches = np.random.default_rng(3).integers(40, 200, (6, 16, 3), np.uint8)
    return cv2.resize(blotches, (400, 140), interpolation=cv2.INTER_CUBIC)


class Plain(unittest.TestCase):
    def test_no_margin_left(self):
        for back, color in ((WHITE, BLACK), (BLACK, WHITE), ((200, 255, 225), (30, 30, 30)), (WHITE, (0, 0, 220))):
            with self.subTest(back=back, color=color):
                self.assertEqual(tighten(letters(page(back), color=color), LOOSE), TEXT)

    def test_a_tail_the_detector_cut_off_is_taken_in(self):
        img = letters(page())
        img[90:100, 96:104] = BLACK  # goes on 2 px below the box
        self.assertEqual(tighten(img, LOOSE), [60, 50, 338, 100])

    def test_dots_and_accents_are_text(self):
        img = letters(page())
        img[42:46, 100:108] = BLACK  # "Й"
        self.assertEqual(tighten(img, LOOSE), [60, 42, 338, 90])

    def test_frames_and_neighbor_lines_arent(self):
        img = letters(page())
        img[40:43] = BLACK  # a frame's corner, inside the box
        img[:, 346:349] = BLACK
        letters(img, [60, 96, 338, 136])  # the next line
        self.assertEqual(tighten(img, LOOSE), TEXT)

    def test_at_the_images_edge(self):
        img = letters(page(), [60, 0, 338, 40])
        self.assertEqual(tighten(img, [50, 0, 348, 48]), [60, 0, 338, 40])

    def test_nothing_to_see_keeps_the_box(self):
        self.assertEqual(tighten(page(), LOOSE), LOOSE)
        self.assertEqual(tighten(letters(page(), color=(235, 235, 235)), LOOSE), LOOSE)


class OnPhoto(unittest.TestCase):
    def test_outline_is_part_of_the_letters(self):
        x0, y0, x1, y1 = tighten(letters(photo(), color=WHITE, outline=BLACK), LOOSE)
        for got, want in zip((x0, y0, x1, y1), (57, 47, 341, 93)):
            self.assertAlmostEqual(got, want, delta=1)

    def test_never_outside_the_box(self):
        img = letters(photo(), color=WHITE, outline=BLACK)
        img[:, 204:212] = WHITE  # something on the photo runs through the text
        box = tighten(img, LOOSE)
        self.assertTrue(42 <= box[1] <= 48 and 92 <= box[3] <= 98, box)
        self.assertAlmostEqual(box[0], 57, delta=1)
        self.assertAlmostEqual(box[2], 341, delta=1)


class Fit(unittest.TestCase):
    def test_lines_and_blocks_follow(self):
        img = letters(letters(page()), [60, 100, 284, 130])
        lines = [{"box": LOOSE, "text": "a"}, {"box": [50, 94, 296, 136], "text": "b"}]
        found = {"w": 400, "lines": lines, "blocks": [{"box": [50, 42, 348, 136], "lines": [0, 1], "text": "a\nb"}]}
        r = fit_boxes(img, found)
        self.assertEqual([line["box"] for line in r["lines"]], [TEXT, [60, 100, 284, 130]])
        self.assertEqual(r["blocks"], [{"box": [60, 50, 338, 130], "lines": [0, 1], "text": "a\nb"}])
        self.assertEqual((r["fitted"], r["w"]), (True, 400))
        self.assertEqual(found["blocks"][0]["box"], [50, 42, 348, 136], "the old entry isn't changed")


if __name__ == "__main__":
    unittest.main()
