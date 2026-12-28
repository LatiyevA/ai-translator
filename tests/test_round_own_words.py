"""What proofreading tells about a translation that has words of its own beside those of the book."""

from unittest import TestCase

from ai_translator.checking import Pair, look_over
from ai_translator.leftovers import not_the_book
from ai_translator.marks import other_language, slip_of_marks
from ai_translator.own_words import slips, slips_beside
from ai_translator.pipeline import paragraph_doubts

SOURCE, TEXT = "他走进房间，看见桌子上放着一封信。", "Он вошёл в комнату и увидел на столе письмо."


class LeftoverTests(TestCase):
    def test_the_words_of_a_model_are_told(self):
        for text in (f"Конечно! Вот перевод: {TEXT}", f"Перевод на русский: {TEXT}", f"Here is the translation: {TEXT}", f"{TEXT} [Прим. пер.: стол низкий]",
                     "Он вошёл в комнату и увидел на столе [неразборчиво].", "Он вошёл в комнату и увидел на столе письмо / послание.", f"Вариант 1: {TEXT}", f"**{TEXT}**", 
                     f"{TEXT} Надеюсь, перевод вам понравится!", f"```{TEXT}```", f'{{"text": "{TEXT}"}}', "Извините, я не могу помочь с этим запросом.",
                     f"{TEXT[:-1]}</p>", "Он вошёл в комнату&nbsp;и увидел на столе письмо.", f"Пользователь просит перевести. {TEXT}", f"{TEXT} Дословно: «на столе лежало письмо»."):
            with self.subTest(text=text):
                self.assertTrue(any("слова о самом переводе" in doubt or "примечание" in doubt for doubt in paragraph_doubts(SOURCE, text)))
                self.assertIn("site_lines", [kind for kind, _ in slips(text)])

    def test_the_words_of_the_book_are_not(self):
        for source, text in (("他翻译的译文：明天见。", "Перевод: до завтра."), ("译注：此处为双关。", "Примечание переводчика: здесь игра слов."), (SOURCE, TEXT),
                             ("作为人工智能，我没有感情。", "Как искусственный интеллект, я не испытываю чувств."), ("是/否？", "Согласиться/отказаться?"),
                             ("他把信翻译好了。", "Он сделал перевод письма."), ("他不能帮她。", "Он не мог ей помочь.")):
            with self.subTest(text=text):
                self.assertIsNone(not_the_book(source, text))

    def test_a_number_that_the_model_gave_the_paragraph(self):
        self.assertEqual(not_the_book(SOURCE, f"1. {TEXT}"), "1.")
        self.assertIsNone(not_the_book("一、他走进房间。", "1. Он вошёл в комнату."))
        self.assertIsNone(not_the_book("", f"1. {TEXT}"))

    def test_one_translation_of_two_paragraphs(self):
        pairs = [Pair(SOURCE, TEXT, "", 1), Pair("外面下着大雪，街上一个人也没有。", TEXT, "", 2), Pair("他点点头。", "Он кивнул.", "", 3), Pair("他点了点头。", "Он кивнул.", "", 4)]
        self.assertIn((2, "Точно так же переведён абзац 1, хотя оригиналы разные."), [(pair.place, reason) for pair, _, reason in look_over(pairs, {}, {})])
        self.assertFalse([pair for pair, *_ in look_over(pairs, {}, {}) if pair.place != 2])

    def test_marks_in_the_wrong_place(self):
        for text, reason in (("Он вошёл , и сел.", "Лишний пробел перед знаком: «вошёл ,»."), ("Он вошёл,и сел.", "Нет пробела после знака: «вошёл,и»."),
                             ("Он вошёл. Сел.Встал.", "Нет пробела после знака: «Сел.Встал»."), ("Он устал.Она ушла.", "Нет пробела после знака: «устал.Она»."), ("Он вошёл,, и сел.", "Два знака вместо одного: «вошёл,,»."),
                             ("Он вошёл и сел..", "Две точки вместо одной или трёх: «сел..»."), ("Он вошёл。", "Китайский знак в русском тексте: «вошёл。»."),
                             ("Он сказал: « идём».", "Лишний пробел внутри кавычек или скобок: «« идём»."), ("Он вошёл в ком- нату.", "Слово разорвано: «ком- нату»."), ("Он сел.1", "Осталась цифра, должно быть от сноски: «сел.1»."), ("Двух- и трёхэтажные дома.", None), ("Он -старший брат.", "Дефис вместо тире: «Он -старший»."),
                             ("Он — старший брат. — Да... — сказал он. Ну?.. «Да!» — т.е. 1,5 км, и т.д.", None), ("«Кто там?» — спросил он (тихо), садясь.", None)):
            with self.subTest(text=text):
                self.assertEqual(slip_of_marks(text), reason)

    def test_a_paragraph_that_begins_with_a_small_letter(self):
        self.assertEqual([place for place, kind, _ in slips_beside(["Он вошёл.", "он сел у окна.", "Она молчала,", "глядя на снег."]) if kind == "spelling"], [1])

    def test_another_language(self):
        text = "Він увійшов до кімнати і побачив на столі лист."
        self.assertTrue(any("не на русском" in doubt for doubt in paragraph_doubts(SOURCE, text)))
        self.assertIsNone(other_language("Онъ вошелъ въ комнату и увидѣлъ на столѣ письмо, а Іванъ и Марія сидѣли тамъ."))
        self.assertIsNone(other_language("Он прочёл вывеску «Їжа» и вошёл."))

    def test_a_translation_beside_its_original_has_its_slips_told_too(self):
        def told(text):
            return [(kind, reason) for _, kind, reason in look_over([Pair(SOURCE, text, "", 1)], {}, {})]

        self.assertEqual(told(TEXT), [])
        self.assertEqual(told("Он вoшёл в комнату и увидел на столе письмо."), [("spelling", "Латинские буквы в русском слове: «вошёл».")])
        self.assertEqual([kind for kind, _ in told("Он вошёл в комнату и увидел на столе ихнее письмо.")], ["grammar"])
        # What the comparison with the original has told is not told again.
        both = told("Он вошёл в комнату и увидел на столе белая письмо.")
        self.assertEqual(len(both), len(set(both)))

    def test_three_in_the_afternoon_is_no_slip(self):
        self.assertEqual([], list(slips("Он проспал с восьми утра до трёх дня.")))
        self.assertTrue(list(slips("Дорога заняла больше трёх дня.")))
