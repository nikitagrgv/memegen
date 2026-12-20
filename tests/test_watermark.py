"""Which texts are watermarks or noise (watermark.py); the examples are from real memes."""
import time
import unittest

import watermark


class Watermark(unittest.TestCase):
    def check(self, found, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(watermark.is_watermark({"text": text}, {}), found)

    def test_watermarks(self):
        self.check(True, "@memepaga", "Группа\n@group", "ТГ: ШИЗЕЮ", "тг:микрочелы", "ТГК:ОБЕ3БОЛ", "VK.COM/RARE_FUN", "http://vk.com/komiks_ru",
                   "vk.ru/group", "Нет, блять\nVk.com/opsto")

    def test_letters_that_look_the_same(self):
        self.check(True, "T\u0413K: 12345678", "T\u0393K: 12345678", "t\u0433: x", "v\u043a.com/x")  # Latin T, K; Greek Γ; Cyrillic к

    def test_other_texts(self):
        self.check(False, "Когда зашёл в ВК", "ТГК", "подпишись на тг", "vk", "Итог: ничего", "")


class Noise(unittest.TestCase):
    def check(self, found, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(watermark.is_noise({"text": text}), found)

    def test_noise(self):
        self.check(True, "4,3K", "54   4,4K  51,2K", "1 д.", "83 Q242 G 19", "i 7,8K", "12.05.2017", "0\n0\nd\n6")

    def test_other_texts(self):
        self.check(False, "R.I.P", "а\nв\nт\nр\nа", "Мне 15", "100 рублей", "AK-47", "я", "...", "")

    def test_a_long_number_takes_no_time(self):
        started = time.perf_counter()
        self.check(False, "1" * 5000 + "!", "1 a " * 2000 + "ab")
        self.assertLess(time.perf_counter() - started, 1)


if __name__ == "__main__":
    unittest.main()
