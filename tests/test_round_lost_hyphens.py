"""Round 421: words written apart that Russian writes with a hyphen, and ranges with their dash."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.pipeline import _tidy


class LostHyphenTests(TestCase):
    def check(self, pairs):
        for text, expected in pairs.items():
            with self.subTest(text):
                self.assertEqual(_tidy(text, "他走了。", []), expected)

    def test_words_that_are_never_apart(self):
        self.check({"Какой то человек": "Какой-то человек", "Кто то пришёл.": "Кто-то пришёл.", "кто нибудь ещё": "кто-нибудь ещё",
                    "какой либо шум": "какой-либо шум", "Кое кто ушёл.": "Кое-кто ушёл.", "Всё таки он ушёл.": "Всё-таки он ушёл.",
                    "из за угла и из под стола": "из-за угла и из-под стола", "Во первых, он устал.": "Во-первых, он устал.",
                    "Он говорил по китайски.": "Он говорил по-китайски."})

    def test_words_that_may_stand_apart(self):
        self.check({text: text for text in ("Он сказал, что то дерево упало.", "Он вспомнил, где то место.", "в третьих странах", "кое с кем",
                                            "шёл по доски", "по прежнему адресу", "Какое то было время!")})

    def test_ranges_and_endings(self):
        self.check({"Ему 10-15 лет.": "Ему 10–15 лет.", "Ждал 2-3 часа.": "Ждал 2-3 часа.", "5-ти летний мальчик": "5-летний мальчик",
                    "3-х этажный дом": "3-этажный дом"})
        self.check({text: text for text in ("Телефон 10-15-20.", "Счёт 3-2 в пользу гостей.", "3-х летних месяцев", "10-ти человек", "дом 5-7")})
