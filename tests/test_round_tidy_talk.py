"""What a model says about its translation, and marks that lost a space, are set right without a request."""

from unittest import TestCase

from ai_translator.leftovers import without_talk
from ai_translator.pipeline import _tidy
from ai_translator.site_words import russian_site_line


class TidyTalkTests(TestCase):
    def test_the_words_of_a_model_go(self):
        for text, expected in (("Вот перевод: Он ушёл.", "Он ушёл."), ("Конечно! Вот литературный перевод:\nОн ушёл.", "Он ушёл."), ("Here is the translation: Он ушёл.", "Он ушёл."),
                               ("```\nОн ушёл.\n```", "Он ушёл."), ("```Он ушёл.```", "Он ушёл."), ("Он ушёл. Надеюсь, перевод вам понравится!", "Он ушёл."),
                               ("Перевод: Он ушёл. Если нужны правки, дайте знать.", "Он ушёл.")):
            with self.subTest(text=text):
                self.assertEqual(_tidy(text, "他走了。", []), expected)

    def test_the_words_of_the_book_stay(self):
        for source, text in (("译文：他走了。", "Перевод: он ушёл."), ("他翻译好了，希望你喜欢。", "Он закончил. Надеюсь, перевод вам понравится!"), ("他走了。", "Вот перевод:")):
            with self.subTest(text=text):
                self.assertEqual(without_talk(text, source), text)

    def test_lost_spaces(self):
        for text, expected in (("Он -старший брат.", "Он — старший брат."), ("Он -то знал, но всё -таки ушёл.", "Он-то знал, но всё-таки ушёл."), ("Он ушёл…но вернулся.", "Он ушёл… но вернулся."),
                               ("По…помогите! Не…не надо. Кто…кто там? Я…я сейчас.",) * 2, ("В 1999г. он купил 5кг риса за 3000р.", "В 1999\u00a0г. он купил 5\u00a0кг риса за 3000\u00a0р.")):
            with self.subTest(text=text):
                self.assertEqual(_tidy(text, "", []), expected)

    def test_a_model_speaks_in_a_line_of_its_own(self):
        for line in ("Надеюсь, перевод вам понравится!", "Вот литературный перевод главы:", "Перевести следующую главу?", "Если нужны правки или уточнения, дайте знать!"):
            self.assertTrue(russian_site_line(line), line)
        for line in ("Надеюсь, вам понравится.", "Если вам нужна помощь, дайте знать.", "Вот письмо:", "— Перевести следующую главу?"):
            self.assertFalse(russian_site_line(line), line)
