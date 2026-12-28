"""What proofreading tells about a translation that has words of its own beside those of the book."""

from unittest import TestCase

from ai_translator.checking import Pair, look_over
from ai_translator.leftovers import not_the_book
from ai_translator.own_words import slips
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

    def test_a_translation_beside_its_original_has_its_slips_told_too(self):
        def told(text):
            return [(kind, reason) for _, kind, reason in look_over([Pair(SOURCE, text, "", 1)], {}, {})]

        self.assertEqual(told(TEXT), [])
        self.assertEqual(told("Он вoшёл в комнату и увидел на столе письмо."), [("spelling", "Латинские буквы в русском слове: «вошёл».")])
        self.assertEqual([kind for kind, _ in told("Он вошёл в комнату и увидел на столе ихнее письмо.")], ["grammar"])
        # What the comparison with the original has told is not told again.
        both = told("Он вошёл в комнату и увидел на столе белая письмо.")
        self.assertEqual(len(both), len(set(both)))
