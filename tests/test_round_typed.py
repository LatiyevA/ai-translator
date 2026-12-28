"""The slips of typing and of a scan in anyone's translation are set right by «unite --tidy», and what is right stays."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.uniting import _tidied


class TypedTests(TestCase):
    def test_slips(self):
        for text, right in (
                ("Он повторял сло- во за словом.", "Он повторял слово за словом."), ("Кто- то пришёл.", "Кто-то пришёл."), ("Да- да, конечно.", "Да-да, конечно."),
                ("Тёмно- синий плащ.", "Тёмно-синий плащ."), ("По- моему, он прав.", "По-моему, он прав."), ("Он пришёл .Она ушла.", "Он пришёл. Она ушла."),
                ("Он.Она.", "Он. Она."), ("И тут…он упал.", "И тут… он упал."), ("Он сказал:- Да.", "Он сказал: — Да."), ("Ему 5лет.", "Ему 5 лет."),
                ("Глава1", "Глава 1"), ("'Да', — сказал он.", "«Да», — сказал он."), ("Он сказал: «Иди сюда.»", "Он сказал: «Иди сюда».")):
            with self.subTest(text):
                self.assertEqual(_tidied(text), right)
                self.assertEqual(_tidied(right), right)

    def test_what_is_right(self):
        for text in ("Одно- и двухэтажные дома.", "Аудио- или видеозапись.", "Я…я не знаю.", "Рок'н'ролл гремел.", "«Да.»", "Ему в 1990 году было 5 лет.", "Он сказал: «Кто там?»", "Кто-то пришёл."):
            with self.subTest(text):
                self.assertEqual(_tidied(text), text)
