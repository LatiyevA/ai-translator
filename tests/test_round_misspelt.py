import unittest

from ai_translator.pipeline import _tidy
from ai_translator.spelling import _MISSPELT, russian_spelling

_WRONG = """
Он хочет вернутся.=Он хочет вернуться.
Она не могла улыбнутся ему.=Она не могла улыбнуться ему.
Пора собиратся в путь.=Пора собираться в путь.
Незнаю, небыло никого.=Не знаю, не было никого.
Вообщем, он прийдёт.=В общем, он придёт.
Имел ввиду это.=Имел в виду это.
В виду того, что шёл дождь, мы остались.=Ввиду того, что шёл дождь, мы остались.
Всё-же он ни как не мог понять, то-ли это сон.=Всё же он никак не мог понять, то ли это сон.
Они ушли в двоём и помогали друг-другу.=Они ушли вдвоём и помогали друг другу.
Будующий праздник чуств.=Будущий праздник чувств.
Тоже самое, через чур много.=То же самое, чересчур много.
Празничный стол, искуственный свет, растояние.=Праздничный стол, искусственный свет, расстояние.
Вследствии этого он решил остатся.=Вследствие этого он решил остаться.
"""
_RIGHT = """
Он может, вернутся они вдвоём.
Он мог, кажется, уйти.
Небылица, небывалый, недуг, неверие, ему неможется.
Прийти, прибыть, ввиду войны.
Искусный мастер сделал расчёт, конечно, здесь.
Чжан-ли и Ван-бы не вернутся.
Он придёт в пустую комнату на конец улицы.
Ни кто иной, ни что другое.
Сонный серебряный праздник.
"""


class MisspeltTests(unittest.TestCase):
    """Slips with one right form are mended when the book is written."""

    def test_wrong(self) -> None:
        for line in _WRONG.strip().splitlines():
            wrong, right = line.split("=")
            with self.subTest(line=wrong):
                self.assertEqual(right, _tidy(wrong, "", []))
                self.assertEqual(right, russian_spelling(right, ""))

    def test_right(self) -> None:
        for line in _RIGHT.strip().splitlines():
            with self.subTest(line=line):
                self.assertEqual(line, russian_spelling(line, ""))

    def test_a_mended_word_is_right(self) -> None:
        for wrong, right in _MISSPELT.items():
            with self.subTest(wrong=wrong):
                self.assertEqual(right.replace("*", " "), russian_spelling(right.replace("*", " "), ""))


if __name__ == "__main__":
    unittest.main()
