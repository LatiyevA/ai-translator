"""Round 432: one relative in place of another."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.pipeline import paragraph_doubts

WRONG = (
    ("她是他的妻子。", "Она была его сестрой."),
    ("他的妹妹来了。", "Пришла его жена."),
    ("我哥哥是老师。", "Мой муж учитель."),
    ("他女儿病了。", "Его сестра заболела."),
    ("他的儿子走了。", "Его брат ушёл."),
    ("她丈夫死了。", "Её брат умер."),
    ("他的妈妈在家。", "Его жена дома."),
)
RIGHT = (
    ("她是他的妻子。", "Она была за ним замужем."),
    ("他和妻子离婚了。", "Он развёлся с женой."),
    ("他的妹妹来了。", "Пришла его младшая сестра."),
    ("小妹妹，你叫什么？", "Девочка, как тебя зовут?"),
    ("哥哥的妻子是老师。", "Жена брата учительница."),
    ("他嫂子走了。", "Жена брата ушла."),
    ("他女儿病了。", "Его девочка заболела."),
    ("他的儿子走了。", "Его мальчик ушёл."),
    ("她丈夫死了。", "Она овдовела, муж погиб."),
    ("这是我丈夫的弟弟。", "Это брат моего мужа."),
    ("这是我丈夫的弟弟。", "Это мой деверь."),
    ("他小姨子来了。", "Пришла сестра жены."),
    ("姐夫来了。", "Пришёл муж сестры."),
    ("外甥女是他妹妹的孩子。", "Племянница, дочь его сестры."),
    ("侄子是他哥哥的儿子。", "Племянник, сын его брата."),
    ("大哥，救命！", "Брат, помоги!"),
    ("老弟，喝酒！", "Выпьем, братец!"),
    ("两兄弟都娶了妻子。", "Оба брата женились."),
    ("师妹看着他。", "Младшая сестра по школе смотрела на него."),
    ("母女俩走了。", "Мать и дочь ушли."),
)


class DoubtTests(TestCase):
    def test_mistakes_are_noticed(self):
        for source, translation in WRONG:
            with self.subTest(source):
                self.assertTrue(paragraph_doubts(source, translation))

    def test_good_translations_pass(self):
        for source, translation in RIGHT:
            with self.subTest(translation):
                self.assertEqual(paragraph_doubts(source, translation), [])
