"""Every sentence of a paragraph is judged by its own words, not by those of its neighbours."""

from __future__ import annotations

import unittest

from ai_translator.pipeline import paragraph_doubts
from ai_translator.sentences import paired_sentences


class Sentences(unittest.TestCase):
    def test_pairs(self) -> None:
        self.assertEqual(paired_sentences("“别去！”他说。她没有回答，转身走进了雨里。天很快黑了。", "— Не ходи! — сказал он. Она не ответила, повернулась и ушла в дождь. Быстро стемнело."),
                         (("“别去！”他说。", "— Не ходи! — сказал он."), ("她没有回答，转身走进了雨里。", "Она не ответила, повернулась и ушла в дождь."), ("天很快黑了。", "Быстро стемнело.")))

    def test_two_sentences_made_one(self) -> None:
        self.assertEqual(paired_sentences("他走进屋。屋里没有人。桌上放着一封没有写完的信。", "Он вошёл в дом, но там никого не было. На столе лежало недописанное письмо."),
                         (("他走进屋。屋里没有人。", "Он вошёл в дом, но там никого не было."), ("桌上放着一封没有写完的信。", "На столе лежало недописанное письмо.")))

    def test_unlike_paragraphs(self) -> None:
        for source, translation in (("他来了。", "Он пришёл."), ("他来了。她走了。", "Он пришёл, а она ушла."), ("", ""),
                                    ("好。他在山里住了十年，每天天不亮就起来练剑，从来没有下过山。", "Десять лет он прожил в горах, поднимался до рассвета, упражнялся с мечом и ни разу не спускался. Хорошо.")):
            with self.subTest(source):
                self.assertEqual(paired_sentences(source, translation), ())

    def test_a_neighbour_hides_nothing(self) -> None:
        # «Старше» of the second sentence says nothing of the first one, and «три» nothing of the apples.
        for source, translation in (("他把门打开。她把窗户关上了。", "Он закрыл дверь. Она закрыла окно."),
                                    ("他买了三个苹果。她等了五天。", "Он купил пять яблок. Она ждала пять дней."),
                                    ("虽然下雨，他还是去了。他没有带伞。", "Он не пошёл, потому что шёл дождь. Но зонта он не взял.")):
            with self.subTest(source):
                self.assertTrue(paragraph_doubts(source, translation))

    def test_free_translations(self) -> None:
        for source, translation in (
            ("他推开门，屋里一个人也没有。桌上的茶还是热的。他知道，那个人刚走不久。", "Он толкнул дверь. В комнате было пусто, но чай на столе ещё не остыл. Значит, хозяин ушёл совсем недавно."),
            ("“你来晚了。”老人头也不抬地说。“路上下雨。”他低声回答。老人叹了口气，给他倒了一杯茶。", "— Опоздал, — буркнул старик, не поднимая головы. — Дождь в пути застал, — тихо ответил он. Старик вздохнул и налил ему чаю."),
            ("雪下了一整夜。天亮的时候，山路已经看不见了。他站在庙门口，心里又冷又空。", "Снег валил всю ночь, и к рассвету горную тропу занесло. Он стоял у ворот храма. На душе было холодно и пусто."),
            ("她今年十七岁，比他小两岁。两个人从小一起长大。村里人都说他们是一对。", "Ей семнадцать, ему на два года больше. Они росли вместе. В деревне все прочили их друг другу."),
        ):
            with self.subTest(source):
                self.assertEqual(paragraph_doubts(source, translation), [])


if __name__ == "__main__":
    unittest.main()
