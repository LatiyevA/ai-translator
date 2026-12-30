"""Which case a verb wants, plain deeds that nobody denied, what was impossible and is stated, ranks by birth and counts of one kind."""

import unittest

from ai_translator.commas import missing_comma
from ai_translator.grammar import disagreement
from ai_translator.pipeline import paragraph_doubts


class DeedsAndRanksTests(unittest.TestCase):
    def test_the_case_that_a_verb_wants(self):
        for text in ("Он помог старика.", "Он владел мечу.", "Он управлял страну.", "Она гордилась сына.", "Он достиг вершину.", "Он поклонился учителя.", "Он подошёл к старый дом.", "Он жил без новой крышу.", "Он вышел из свою комнату."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))
        for text in ("Помог старик.", "Он махнул рукой.", "Он воспользовался случаем.", "Торговал сорок лет кряду.", "Он пришёл к построенному отцом дому.", "Выполняя задания, он устал.", "Синяя чашка разбилась."):
            with self.subTest(text=text):
                self.assertIsNone(disagreement(text))

    def test_a_pronoun_and_a_far_verb(self):
        for text in ("Она на одном дыхании взлетел на шестой этаж.", "За всю жизнь она ни у кого ничего не просил.", "Она вышиб дверь ногой.", "Он на рынке купила рыбу."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))
        for text in ("То, что она на рынке купила, он выбросил.", "Она и он пришли.", "Она стол к обеду накрыла.", "Он через час пришёл."):
            with self.subTest(text=text):
                self.assertIsNone(disagreement(text))

    def test_nor_wants_not(self):
        for text in ("Старейшины препирались, но так ни к чему и пришли.", "Зверь отходил от него ни на шаг."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))
        for text in ("Как бы тяжело ни приходилось, он терпел.", "Он явился ни свет ни заря.", "Враг ушёл ни с чем.", "Я вернусь, чего бы это ни стоило.", "Он толкнул дверь: в комнате ни души."):
            with self.subTest(text=text):
                self.assertIsNone(disagreement(text))

    def test_a_plain_deed_that_nobody_denied(self):
        for source, translation in (("老人把最后一口烟抽完，慢慢站起身来。", "Старик докурил и не поднялся."), ("他攒了三年的钱，在城南买下一间铺面。", "Три года он копил деньги и не купил лавку на южной окраине."), ("春天一到，杜鹃花全开了。", "Весной рододендроны не зацвели.")):
            with self.subTest(source=source):
                self.assertTrue(paragraph_doubts(source, translation))
        for source, translation in (("门锁着。", "Дверь не открывалась."), ("那把椅子少了一条腿。", "У стула не хватало ножки."), ("他忍住了笑。", "Он едва не рассмеялся."), ("他坐着。", "Он не стоял, а сидел.")):
            with self.subTest(source=source):
                self.assertEqual(paragraph_doubts(source, translation), [])

    def test_the_impossible_that_is_stated(self):
        for source, translation in (("他的话还没说完，电话就断了。", "Он успел договорить, как связь прервалась."), ("他睡不着。", "Он уснул."), ("他不敢说话。", "Он осмелился заговорить.")):
            with self.subTest(source=source):
                self.assertTrue(paragraph_doubts(source, translation))
        for source, translation in (("没有人不知道。", "Об этом знал каждый."), ("除了他，没有人知道。", "Он один знал об этом."), ("他不想死。", "Он хотел жить.")):
            with self.subTest(source=source):
                self.assertEqual(paragraph_doubts(source, translation), [])

    def test_ranks_and_counts(self):
        for source, translation in (("竟然是二少爷！", "Это был третий молодой господин!"), ("我数到三。", "Я считаю до пяти."), ("这孩子三岁能背诗，五岁能写字。", "В четыре года мальчик читал стихи, в пять лет писал иероглифы."),
                                    ("两个小道士抬着一桶水上山。", "Трое послушников тащили в гору ведро воды."), ("还剩最后十秒。", "Оставалось двенадцать секунд.")):
            with self.subTest(source=source):
                self.assertTrue(paragraph_doubts(source, translation))
        for source, translation in (("三叔来了。", "Пришёл третий дядя."), ("七长老和九长老素来不和。", "Седьмой и девятый старейшины издавна не ладили."), ("两杯酒下肚，他的话就多了起来。", "После второй чарки язык у него развязался.")):
            with self.subTest(source=source):
                self.assertEqual(paragraph_doubts(source, translation), [])

    def test_a_clause_that_has_begun(self):
        self.assertIsNone(missing_comma("Перейдите к первому символу, начиная с которого надо изменить слово."))


if __name__ == "__main__":
    unittest.main()
