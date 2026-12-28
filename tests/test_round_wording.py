"""Slips that a Russian reader sees at once: they are found in a translation without its original, and those with one right form are mended."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.alone import _slips
from ai_translator.grammar import disagreement
from ai_translator.spelling import russian_spelling

MENDED = """
Согласно приказа, все должны явиться.|Согласно приказу, все должны явиться.
Он оплатил за проезд.|Он заплатил за проезд.
Обоих сестёр увели.|Обеих сестёр увели.
По приезду он позвонил.|По приезде он позвонил.
По окончанию боя все ушли.|По окончании боя все ушли.
Их не было не души.|Их не было ни души.
Он не чуть не испугался.|Он ничуть не испугался.
Он не когда не лгал.|Он никогда не лгал.
Она была самая красивейшая.|Она была красивейшая.
Он хотел, что бы она ушла.|Он хотел, чтобы она ушла.
Кто бы это не был, он не прав.|Кто бы это ни был, он не прав.
Как бы то не было, он ушёл.|Как бы то ни было, он ушёл.
Она сидела на против.|Она сидела напротив.
Он вышел от туда.|Он вышел оттуда.
По чему ты плачешь?|Почему ты плачешь?
Они жили дружно не смотря не на что.|Они жили дружно несмотря ни на что.
Он ударил её мечём.|Он ударил её мечом.
Врачём он не был.|Врачом он не был.
Он видет её и ненавидет.|Он видит её и ненавидит.
Он хочит есть.|Он хочет есть.
"""
RIGHT = """
Он оплатил проезд.
Он оплатил за него счёт.
Обоих братьев увели.
Что бы он ни говорил, ему не верили.
Что бы такое сделать?
По приезду гостей было видно, что праздник удался.
Самый ближайший город далеко.
По чему он бил, никто не знал.
Мы бережём и печём хлеб.
Луна освещала двор.
Дерево срубил отец.
Письмо написал он.
Меч взяла она.
Дверь открыл слуга.
Дом построила вся деревня.
Армия была мала, город стоял пуст.
Море было спокойно.
Мать была больна.
Мир стал другим, и лицо стало бледным.
Лучше десять друзей, чем один враг.
Его роль имела значение.
"""


class WordingTests(TestCase):
    def test_mended(self):
        for line in MENDED.strip().splitlines():
            text, right = line.split("|")
            with self.subTest(text):
                self.assertEqual(russian_spelling(text, ""), right)
                self.assertEqual(russian_spelling(right, ""), right)

    def test_right(self):
        for text in RIGHT.strip().splitlines():
            with self.subTest(text):
                self.assertEqual(russian_spelling(text, ""), text)
                self.assertEqual(disagreement(text), None)
                self.assertEqual([slip for slip in _slips(text) if slip[0] == "grammar"], [])

    def test_what_does_not_agree(self):
        for text, slip in (("Дерево упал.", "Дерево упал"), ("Солнце светил ярко.", "Солнце светил"), ("Его мать умер.", "Его мать умер"), ("Армия отступил.", "Армия отступил"),
                           ("Меч упала на пол.", "Меч упала"), ("Он взял свою меч.", "свою меч")):
            with self.subTest(text):
                self.assertEqual(disagreement(text), slip)

    def test_what_nobody_says(self):
        for text, word in (("Он ложил книги на стол.", "ложил"), ("Ихний дом сгорел.", "Ихний"), ("Он имел большую роль в войне.", "имел большую роль"),
                           ("Это играло большое значение.", "играло большое значение"), ("Он скучал за домом.", "скучал за домом"), ("Ему больше восемнадцать лет.", "больше восемнадцать")):
            with self.subTest(text):
                self.assertTrue(any(kind == "grammar" and f"«{word}»" in message for kind, message in _slips(text)), _slips(text))
