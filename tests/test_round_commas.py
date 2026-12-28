"""The commas that a hurried translation leaves out are found and put in."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.alone import _slips
from ai_translator.commas import russian_commas
from ai_translator.uniting import _tidied


class CommaTests(TestCase):
    def test_commas_that_are_missing(self):
        for text in ("Он сказал, что придёт завтра.", "Я знаю, что ты здесь.", "Она не знала, что делать.", "Всё, что он видел, исчезло.", "Он пришёл, чтобы помочь.",
                     "Человек, который стоял у двери, обернулся.", "Он увидел девушку, которую искал.", "Ей показалось, что кто-то идёт.", "Он был слишком слаб, чтобы встать.",
                     "— Говорят, что он умер."):
            for word in ("что", "чтобы", "который", "которую"):
                with self.subTest(text):
                    self.assertEqual(russian_commas(text.replace(f", {word} ", f" {word} ")), text)
        self.assertEqual(_tidied("- Он сказал что придёт."), "— Он сказал, что придёт.")
        self.assertEqual(_slips("Утром он сказал что придёт завтра."), [("spelling", "Нет запятой: «сказал, что».")])

    def test_what_needs_none(self):
        for text in ("Говори что хочешь.", "Знаешь что, уходи.", "Он говорил что угодно, лишь бы его слушали.", "Он сказал что-то невнятное.", "Для того чтобы уйти, нужно время.",
                     "Он пришёл лишь чтобы помочь.", "Вместо того чтобы спать, он читал.", "Потому что так надо.", "Он спросил который час.", "Это уже который раз.", "Один из которых упал.",
                     "Дом, в котором он жил, и сад, который он любил.", "Девушка, глаза которой блестели, встала.", "И чтобы не терять времени, он ушёл.", "Не то чтобы он боялся.",
                     "Он ел всё что попало.", "Только что он был тут.", "Тем более что он ушёл.", "Разве что дождь пойдёт.", "Он знает что к чему."):
            with self.subTest(text):
                self.assertEqual(russian_commas(text), text)
