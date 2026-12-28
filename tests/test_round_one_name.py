"""A place or a school keeps one name through the book, though no glossary has it."""

from unittest import TestCase

from ai_translator.checking import Pair, look_over

LINES = [
    ("他来到青云门。", "Он пришёл в секту Лазурных Облаков."), ("青云门的弟子很多。", "В секте Лазурных Облаков было много учеников."), ("山上，青云门灯火通明。", "На горе секта Лазурных Облаков сияла огнями."),
    ("她住在洛阳城。", "Она жила в Лояне."), ("洛阳城里下雨了。", "В Лояне пошёл дождь."), ("他离开洛阳城。", "Он покинул Лоян."),
] * 3


class OneNameTests(TestCase):
    def told(self, *lines, glossary=None):
        pairs = [Pair(source, text, "", place) for place, (source, text) in enumerate([*LINES, *lines], 1)]
        return [(pair.place, reason) for pair, kind, reason in look_over(pairs, glossary or {}, {}) if kind == "title_varies"]

    def test_another_name_is_told(self):
        self.assertEqual(self.told(("他回到青云门。", "Он вернулся в школу Синего Неба."), ("他没有见过洛阳城。", "Он никогда не видел Чанъань.")), [
            (19, "青云门 в книге обычно «Лазурных Облаков» (9), а здесь «Синего Неба»."), (20, "洛阳城 в книге обычно «Лоян» (9), а здесь «Чанъань».")])

    def test_a_translation_that_does_not_name_it_is_left_alone(self):
        self.assertEqual(self.told(("他回到青云门。", "Он вернулся в свою школу."), ("李明离开了洛阳城。", "Тогда Ли Мин покинул город."), ("青云门的人笑了。", "Лазурные Облака засмеялись.")), [])

    def test_the_glossary_has_its_own_check(self):
        self.assertEqual(self.told(("他回到青云门。", "Он вернулся в школу Синего Неба."), glossary={"青云门": "секта Лазурных Облаков"}), [])
