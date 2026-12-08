"""Grouping detected text lines into text blocks. The boxes are real detections on memes."""
import unittest

from annotator.blocks import group_lines, same_block


def lines(*items):
    return [{"box": list(box), "text": text, "score": 0.9} for box, text in items]


def texts(blocks):
    return [b["text"] for b in blocks]


class TwoLineCaptions(unittest.TestCase):
    def test_caption_in_two_rows_is_one_block(self):
        # "Woman yelling at a cat": a yellow two-row caption on a photo patch
        blocks = group_lines(lines(
            ([62, 198, 288, 226], "ПРОСТИ МЕНЯ, ЛЮБИМЫЙ!"),
            ([8, 228, 318, 258], "Я ВСЁ ПОНЯЛА: Я ЛЮБЛЮ ТОЛЬКО ТЕБЯ!"),
        ))
        self.assertEqual(texts(blocks), ["ПРОСТИ МЕНЯ, ЛЮБИМЫЙ!\nЯ ВСЁ ПОНЯЛА: Я ЛЮБЛЮ ТОЛЬКО ТЕБЯ!"])
        self.assertEqual(blocks[0]["box"], [8, 198, 318, 258])
        self.assertEqual(blocks[0]["lines"], [0, 1])

    def test_rows_found_in_any_order(self):
        blocks = group_lines(lines(
            ([324, 778, 885, 889], "МАТЕРИАЛОМ"),
            ([135, 651, 1058, 796], "АВЫ ПОДУМАЙТЕ НАД"),  # the rows overlap a bit: big Impact letters
        ))
        self.assertEqual(texts(blocks), ["АВЫ ПОДУМАЙТЕ НАД\nМАТЕРИАЛОМ"])
        self.assertEqual(blocks[0]["lines"], [1, 0])  # reading order

    def test_top_and_bottom_captions_stay_apart(self):
        blocks = group_lines(lines(
            ([187, 0, 1018, 126], "ЯПОКА НА ПЕРЕКУР"),
            ([135, 651, 1058, 796], "АВЫ ПОДУМАЙТЕ НАД"),
            ([324, 778, 885, 889], "МАТЕРИАЛОМ"),
            ([1046, 862, 1199, 899], "risovach.ru"),  # small watermark next to the caption
        ))
        self.assertEqual(texts(blocks), ["ЯПОКА НА ПЕРЕКУР", "АВЫ ПОДУМАЙТЕ НАД\nМАТЕРИАЛОМ", "risovach.ru"])

    def test_gap_between_rows_of_smaller_text(self):
        blocks = group_lines(lines(
            ([145, 0, 456, 48], "Моё любимое"),
            ([189, 57, 412, 99], "животное"),
            ([106, 434, 476, 524], "ДУШНИЛА"),
        ))
        self.assertEqual(texts(blocks), ["Моё любимое\nживотное", "ДУШНИЛА"])

    def test_long_paragraph_is_one_block(self):
        rows = [([112, 213 + 36 * i, 700, 248 + 36 * i], f"row {i}") for i in range(5)]
        blocks = group_lines(lines(*rows))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["lines"], [0, 1, 2, 3, 4])


class SeparateTexts(unittest.TestCase):
    def test_labels_on_a_picture(self):
        blocks = group_lines(lines(
            ([11, 0, 921, 140], "every girl wishes"),
            ([867, 292, 963, 347], "Car"),
            ([0, 627, 154, 682], "House"),
            ([779, 849, 994, 899], "Husband"),
        ))
        self.assertEqual(texts(blocks), ["every girl wishes", "Car", "House", "Husband"])

    def test_title_and_much_smaller_subtitle(self):
        # stacked closely, but letters of very different size: different texts
        self.assertFalse(same_block([100, 100, 600, 200], [100, 205, 600, 240]))

    def test_far_apart_rows_of_the_same_size(self):
        self.assertFalse(same_block([50, 20, 600, 80], [50, 500, 600, 560]))

    def test_rows_that_do_not_overlap_horizontally(self):
        # two captions side by side at the same height, a big gap between them
        self.assertFalse(same_block([0, 0, 200, 40], [500, 0, 700, 40]))


class OneRowInPieces(unittest.TestCase):
    def test_pieces_of_a_row_are_joined_with_spaces(self):
        blocks = group_lines(lines(
            ([120, 12, 220, 41], "world"),
            ([10, 10, 100, 40], "hello"),
        ))
        self.assertEqual(texts(blocks), ["hello world"])


class Output(unittest.TestCase):
    def test_nothing_found(self):
        self.assertEqual(group_lines([]), [])

    def test_score_is_the_mean_and_empty_text_is_skipped(self):
        ls = [{"box": [0, 0, 100, 30], "text": "a", "score": 1.0}, {"box": [0, 32, 100, 62], "text": "", "score": 0.5}]
        (block,) = group_lines(ls)
        self.assertEqual((block["text"], block["score"]), ("a", 0.75))


if __name__ == "__main__":
    unittest.main()
