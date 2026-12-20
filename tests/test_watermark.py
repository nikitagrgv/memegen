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

    def test_times_dates_and_counts(self):
        self.check(True, "8 июля 2020, 13:07", "4:42 PM", "7:48 АМ · 7 апр. 2025 г. · 116,2 тыс. просмотра", "15,1 тыс.", "132нед.", "16 мин назад",
                   "1,3 тыс. Q 525 G12", "7.7K i 51K □↑", "22 Июл в 22:56", "вчера в 20:30", "Сегодня, 31 июля", "Tue, 08/01/2017", "JAN 3 2024",
                   "2:14 AM · May 19, 2024", "53,241 likes • 3h 17m", "Мне нравится 943", "ноября\n2016", "ПОНЕДЕЛЬНИК, 8 АВГУСТА 2022, 22:50",
                   "24 \u0444e\u0432p 2024\u0433, 17:03")  # фeвp with a Latin e and p

    def test_a_part_of_a_normal_text(self):
        self.check(False, "СКОРО 1 СЕНТЯБРЯ", "СЕГОДНЯ НЕ\n9МАЯ", "сука 15:02", "Мой будильник\n06:50\n06:55\n07:00\n07:05\n07:10",
                   "наберем 2013 лайков?!", "5090 за 100к куплю", "Что я ожидал от 2014 года\n10 лет назад", "Я в 7 лет", "2016 год",
                   "Маргарита\nсегодня в 16:15", "КОГДА УЖЕ 5 УТРА А ТЕБЕ ВСТАВАТЬ В 7:00", "1PM Wake up\n2PM\n3 PM\n4PM\n5PM")

    def test_numbers_that_arent_times_dates_or_counts(self):
        self.check(False, "x+2y=6", "A) 178  Б) 192  B) 180  Г) 167", "A-50\nД- 100\nM - 200", "3P2P-70", "*M3H6", "1001MEM.RU")

    def test_other_texts(self):
        self.check(False, "R.I.P", "а\nв\nт\nр\nа", "Мне 15", "100 рублей", "AK-47", "я", "...", "")

    def test_a_long_number_takes_no_time(self):
        started = time.perf_counter()
        self.check(False, "1" * 5000 + "!", "1 a " * 2000 + "ab", "1," * 5000 + "!", "сегодня " * 2000, "май " * 2000)
        self.assertLess(time.perf_counter() - started, 1)


if __name__ == "__main__":
    unittest.main()
