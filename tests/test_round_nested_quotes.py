"""Round 418: quotes in quotes, single quotes and brackets as a Russian book prints them."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import random
from unittest import TestCase

from ai_translator.pipeline import _tidy
from ai_translator.tidy import russian_quotes

PRINTED = (
    ('Он сказал: "Это "Дракон"".', "Он сказал: «Это „Дракон“»."), ('""Привет""', "«„Привет“»"), ('"Да", "нет"', "«Да», «нет»"),
    ("«Он сказал: ‘Иди’», — подумал он.", "«Он сказал: „Иди“», — подумал он."), ("“Он сказал: ‘Иди!’”", "«Он сказал: „Иди!“»"), ("‘Да’ и ‘нет’", "«Да» и «нет»"),
    ("Он ушёл( тихо ).", "Он ушёл (тихо)."), ("Дракон(ур. 5)", "Дракон (ур. 5)"),
)
LEFT = ("Читал „Сон“ и «Троецарствие».", "«Он читал „Сон“»", "О’Нил ушёл.", "Группа ’n’ и Чжан", "Друг(и) ушли", "Сказал(а) она", "5(пять)", "«„Сон“ — хорошая книга»")


class NestedQuotesTests(TestCase):
    def test_what_is_put_right(self):
        for text, printed in PRINTED:
            with self.subTest(text=text):
                self.assertEqual(_tidy(text, "他走了。", []), printed)

    def test_what_stays(self):
        for text in LEFT:
            with self.subTest(text=text):
                self.assertEqual(_tidy(text, "他走了。", []), text)

    def test_a_text_with_its_quotes_does_not_change_again(self):
        chance = random.Random(418)
        for _ in range(3000):
            text = "".join(chance.choice(("«", "»", "„", "“", "”", '"', "‘", "’", "(", ")", " ", " ", ".", ", ", "да", "Он", "нет ", "— ")) for _ in range(chance.randint(3, 14)))
            once = russian_quotes(text)
            with self.subTest(text=text):
                self.assertEqual(russian_quotes(once), once)
