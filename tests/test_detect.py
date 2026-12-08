"""The real detector on a generated meme: a two-row caption must come out as one text block.
Skipped when the OCR model isn't downloaded yet (the annotator downloads it on its first run)."""
import difflib
import unittest
from pathlib import Path

import numpy as np

try:
    from PIL import Image, ImageDraw, ImageFont

    from annotator import detect
    READY = detect.model_path().is_file()
except ImportError:
    READY = False

FONTS = ["impact.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/Library/Fonts/Arial Bold.ttf"]
TOP = "ВЕРХНИЙ ТЕКСТ"
ROW1, ROW2 = "ПРОСТИ МЕНЯ, ЛЮБИМЫЙ!", "Я ВСЁ ПОНЯЛА: Я ЛЮБЛЮ ТОЛЬКО ТЕБЯ!"


def font(size):
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return None


def meme():
    """A noisy "photo" with a caption at the top and a yellow two-row caption with an outline at the bottom."""
    rng = np.random.default_rng(7)
    y, x = np.mgrid[0:480, 0:640]
    bg = np.stack([(x * 0.3 + 40), (y * 0.3 + 60), (x * 0.1 + y * 0.1 + 80)], axis=2)
    img = Image.fromarray(np.clip(bg + rng.normal(0, 18, bg.shape), 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    big, small = font(44), font(30)
    d.text((320, 50), TOP, font=big, fill="white", stroke_width=3, stroke_fill="black", anchor="mm")
    d.text((320, 372), ROW1, font=small, fill=(255, 230, 0), stroke_width=2, stroke_fill="black", anchor="mm")
    d.text((320, 410), ROW2, font=small, fill=(255, 230, 0), stroke_width=2, stroke_fill="black", anchor="mm")
    return np.ascontiguousarray(np.asarray(img)[:, :, ::-1])  # RGB → BGR


@unittest.skipUnless(READY, "OCR model not downloaded yet: run the annotator once")
class Detect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if font(30) is None:
            raise unittest.SkipTest("no bold TrueType font with Cyrillic found")
        cls.result = detect.Detector()(meme())

    def test_two_row_caption_is_one_block(self):
        blocks = self.result["blocks"]
        self.assertEqual(len(blocks), 2, [b["text"] for b in blocks])
        top, caption = blocks
        self.assertEqual(len(caption["lines"]), 2)
        x0, y0, x1, y1 = caption["box"]
        self.assertTrue(y0 < 372 < 410 < y1, caption["box"])

    def test_text_is_read(self):
        top, caption = self.result["blocks"]
        similar = lambda a, b: difflib.SequenceMatcher(None, a, b).ratio()
        self.assertGreater(similar(top["text"], TOP), 0.8, top["text"])
        self.assertGreater(similar(caption["text"], f"{ROW1}\n{ROW2}"), 0.8, caption["text"])


if __name__ == "__main__":
    unittest.main()
