import unittest

from ai_translator.gender import pronoun_doubt
from ai_translator.grammar import disagreement
from ai_translator.negations import strange_negation
from ai_translator.sentence_numbers import number_doubt

_WRONG = """
Она осторожно вскрыл конверт.|осторожно вскрыл
Он одним духом взбежала на десятый этаж.|взбежала
Она охрип и долго кашляла.|охрип
Начальник обещал прибавку, но она всё равно ушёл.|она всё равно ушёл
Он уволился и открыла маленькую закусочную.|открыла
Полицейский снял наручники и сказала, что взяли не того.|сказала
Старик молча покачала головой.|покачала
Девушка нехотя кивнул.|кивнул
Дождь перестала, выглянуло солнце.|Дождь перестала
Лодка уже отчалился от берега.|отчалился
Никто отозвался.|Никто отозвался
Он долго мог выговорить ни слова.|ни слова
Борода дрогнула, но он так ничего и сказал.|ничего и сказал
Она никогда туда ходила одна.|никогда туда ходила
"""
_RIGHT = """
Она осторожно вскрыла конверт.
Он запер дверь и ушёл.
Она убрала летающий меч и опустилась во двор.
Зима в тот год выдалась лютая.
Он снял шляпу, и вошла мать.
Дверь открылась, и вошла старуха.
Меч держала она.
Она на стол поставила лампу.
Он ничего и никого не боялся.
Он так никогда и не узнал правды.
Никто, кроме него, об этом не знал.
Ничего, всё пройдёт.
— Кто там? — Никто. Он ушёл.
Ни один мускул не дрогнул на его лице.
Тысяча солдат полегла в том бою.
Он сказал своё, и она снова замолчала.
То, что он сделал, она запомнила навсегда.
"""


class FarAgreementTests(unittest.TestCase):
    def test_a_verb_far_from_its_subject(self):
        for line in _WRONG.strip().splitlines():
            text, words = line.split("|")
            with self.subTest(text=text):
                self.assertIn(words, disagreement(text) or "")

    def test_right_russian(self):
        for text in _RIGHT.strip().splitlines():
            with self.subTest(text=text):
                self.assertIsNone(disagreement(text))

    def test_a_denial_that_the_original_does_not_have(self):
        for source, translation in (
            ("他忽然想起了母亲的话。", "Он не вспомнил слова матери."), ("老人打开了门。", "Старик не открыл дверь."), ("他们终于胜利了。", "Они наконец не победили."),
            ("她哭了很久。", "Она долго не плакала."), ("士兵们撤退了。", "Солдаты не отступили."),
        ):
            with self.subTest(source=source):
                found = strange_negation(source, translation)
                self.assertIsNotNone(found)
                self.assertTrue(found[2].startswith("не "))
        for source, translation in (
            ("我记得他。", "Я его не забыл."), ("他还在睡。", "Он до сих пор не проснулся."), ("我喜欢安静。", "Не люблю шум."), ("他差点哭出来。", "Он чуть не заплакал."),
            ("除了他，所有的人都知道这件事。", "Только он один об этом и не знал."), ("师父让他留下。", "Учитель попросил его не уходить."),
        ):
            with self.subTest(source=source):
                self.assertIsNone(strange_negation(source, translation))

    def test_a_pronoun_that_nothing_explains(self):
        self.assertIsNotNone(pronoun_doubt("他的伞被风吹翻了。", "Ветер вывернул её зонт."))
        self.assertIsNotNone(pronoun_doubt("主编退回了他的稿子。", "Главный редактор вернул ей рукопись."))
        for source, translation in (("他对此感激不尽。", "Он был ей благодарен до гроба."), ("他的伞被风吹翻了。", "Шляпа слетела, и ветер вывернул её."), ("他把药倒进茶里。", "Он подсыпал ей в чашку яд.")):
            with self.subTest(source=source):
                self.assertIsNone(pronoun_doubt(source, translation))

    def test_a_person_who_became_another(self):
        self.assertIsNotNone(pronoun_doubt("我赶到渡口时，船已经离了岸。", "Когда он добежал до переправы, лодка уже отчалила."))
        self.assertIsNotNone(pronoun_doubt("你昨天去哪儿了", "Где он вчера был"))
        self.assertIsNone(pronoun_doubt("我赶到渡口时，船已经离了岸。", "Когда я добежал до переправы, лодка уже отчалила."))
        self.assertIsNone(pronoun_doubt("我的狗跑了。", "Мой пёс убежал, и он не вернётся."))

    def test_counts_of_one_more_kind(self):
        for line in """
她嫁过来三年。|Она замужем четыре года.|Она замужем три года.
他一连打了三个喷嚏。|Он чихнул четыре раза подряд.|Он чихнул три раза подряд.
我喝了三大杯水。|Я выпил четыре большие кружки воды.|Я выпил три большие кружки воды.
路上只留下两道车辙。|На дороге остались три колеи.|На дороге остались две колеи.
把东西装进两个纸箱。|Она сложила вещи в три коробки.|Она сложила вещи в две коробки.
两国停战了。|Три страны заключили перемирие.|Две страны заключили перемирие.
她买了四条。|Она купила две штуки.|Она купила четыре штуки.
""".strip().splitlines():
            source, wrong, right = line.split("|")
            with self.subTest(source=source):
                self.assertIsNotNone(number_doubt(source, wrong))
                self.assertIsNone(number_doubt(source, right))


if __name__ == "__main__":
    unittest.main()
