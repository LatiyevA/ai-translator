"""Nouns in the wrong case, verbs of the wrong number and commas that are lost."""

import unittest

from ai_translator.commas import missing_comma, russian_commas
from ai_translator.declension import every_form, wrong_form
from ai_translator.grammar import disagreement
from ai_translator.pipeline import double_word, paragraph_doubts


class CasesOfNounsTests(unittest.TestCase):
    def test_a_noun_after_a_preposition(self):
        for text in ("Он жил в кармана.", "Она вышла из комнате.", "Они подошли к столом.", "Дверь в комната закрыта.", "Он сидел у окну.", "Он вернулся без шапкой.", "Между деревням бежит ручей."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))

    def test_an_adjective_beside_a_noun(self):
        for text in ("Он вывел огромная иероглиф.", "Старая дом стоял на холме.", "Под каменной мостом темно.", "Реку сковало толстой льдом.", "Он поднялся на десятая этаж.", "Полководец вручил тайная рецепт."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))

    def test_words_that_point_and_count(self):
        for text in ("Он любил свою город.", "Каждая вечер он гулял.", "Прошло пять столом.", "Он купил три стулья.", "Эту дом построил дед."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))

    def test_right_russian_passes(self):
        for text in (
            "Его позвали в гости и в солдаты.", "Он ушёл из дому.", "Дом, построенный отцом, стоял на берегу реки.", "Он был слаб здоровьем, но силён духом.", "На третьем этаже погас свет.", "Три долгих удара колокола.",
            "О император, выслушай меня!", "Мимо птица пролетела.", "После отец молчал.", "Старик снял фартук и взялся за дело.", "Стая за стаей тянулись на юг.", "Муж и жена развелись.", "Ни он, ни она не ответили.",
            "Отец, мать, сын погибли.", "Риса осталось мало.", "Воду приходилось носить из колодца.", "Она правил не знала.", "В лесу и на лугу, во рту и на берегу.", "Главный редактор журнала вышел.", "Верный слову человек.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(disagreement(text))

    def test_the_number_of_a_verb(self):
        for text in ("Лифт сломались, пришлось идти пешком.", "Колёса скрипел по камням.", "Самолёт опоздали на два часа.", "Он всякий раз трижды проверяли замок.", "Оба заговорил разом.", "Учитель провёл в затворе десять лет и вышли на свет."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))

    def test_the_forms_are_right(self):
        forms = every_form()
        for form, meaning in (("отцу", ("dat", "one", "he")), ("окном", ("ins", "one", "it")), ("рекою", ("ins", "one", "she")), ("деревень", ("gen", "many", "she")), ("огня", ("gen", "one", "he")), ("книг", ("gen", "many", "she"))):
            with self.subTest(form=form):
                self.assertIn(meaning, forms[form])
        self.assertNotIn(("nom", "many", "he"), forms["кармана"])
        self.assertIsNone(wrong_form(""))

    def test_lost_commas(self):
        for text, right in {
            "Дом в котором он жил сгорел.": "Дом, в котором он жил сгорел.", "Он жалел о том что ушёл.": "Он жалел о том, что ушёл.", "Стояла такая жара что собаки ленились лаять.": "Стояла такая жара, что собаки ленились лаять.",
            "Поезд ушёл когда он выбежал на перрон.": "Поезд ушёл, когда он выбежал на перрон.", "Он сделал вид что спит.": "Он сделал вид, что спит.",
        }.items():
            with self.subTest(text=text):
                self.assertEqual(russian_commas(text), right)
                self.assertIsNotNone(missing_comma(text))
        for text in ("Слова, произнести которые значит проиграть.", "Один из которых ушёл.", "Уж если решил, не сдвинешь.", "В том, что он сказал, была правда.", "То, во что он верил."):
            with self.subTest(text=text):
                self.assertIsNone(missing_comma(text))

    def test_a_denial_beside_a_word_that_ends_or_refuses(self):
        for source, translation in (("他把车停在路边，熄了火。", "Он не остановил машину у обочины и заглушил мотор."), ("他删掉了那条短信，假装什么也没收到。", "Он не удалил сообщение и сделал вид, что ничего не получал."),
                                    ("两国签订了停战协议。", "Две страны не подписали перемирие."), ("她考虑了三天，最后还是拒绝了。", "Она не думала три дня и в конце концов отказалась.")):
            with self.subTest(source=source):
                self.assertTrue(any("без отрицания" in doubt for doubt in paragraph_doubts(source, translation)))
        for source, translation in (("他赢了。", "Он не проиграл."), ("天还没亮，街上一个人也没有。", "Ещё не рассвело, на улице не было ни души."), ("他戒烟了。", "Сигарет он больше не курил."),
                                    ("三天之内把人找回来，否则提头来见！", "Даю три дня: не вернёшь его, головы не сносить!"), ("比我大三岁的表哥先开了口。", "Первым заговорил мой двоюродный брат, на три года меня старше.")):
            with self.subTest(source=source):
                self.assertEqual(paragraph_doubts(source, translation), [])

    def test_a_thing_named_twice(self):
        self.assertIsNotNone(double_word("Ноги ноги дрожали."))
        self.assertTrue(any("дважды" in doubt for doubt in paragraph_doubts("她慢慢站起来，腿还在发抖。", "Она медленно встала, ноги ноги ещё дрожали.")))
        self.assertFalse(any("дважды" in doubt for doubt in paragraph_doubts("他慢慢地走着。", "Он медленно медленно шёл.")))


if __name__ == "__main__":
    unittest.main()
