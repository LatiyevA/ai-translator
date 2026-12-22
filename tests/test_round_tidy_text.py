"""Chinese punctuation and stray formatting in an accepted translation do not reach the book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.formats import Unit
from ai_translator.pipeline import Piece, _translations
from ai_translator.tidy import russian_punctuation, russian_quotes, without_formatting

CASES = (
    ("Он ушёл。", "Он ушёл."),
    ("Он сказал：«Пойдём，быстрее！»", "Он сказал: «Пойдём, быстрее!»"),
    ("Она（смеясь）ушла。", "Она (смеясь) ушла."),
    ("Он думал……", "Он думал…"),
    ("В 12：30，на станции", "В 12:30, на станции"),
    ("3，5 метра", "3,5 метра"),
    ("Он читал《Сон》вслух", "Он читал «Сон» вслух"),
    ("«Он читал《Сон》вслух»", "«Он читал „Сон“ вслух»"),
    ("Он——ушёл", "Он — ушёл"),
    ("— Но я——", "— Но я —"),
    ("「Да」，— сказал он。", "«Да», — сказал он."),
    ("Да，⟦A1⟧нет⟦A2⟧。", "Да, ⟦A1⟧нет⟦A2⟧."),
    ("⟦A1⟧Да⟦A2⟧，нет", "⟦A1⟧Да⟦A2⟧, нет"),
    ("Как？！Что", "Как?! Что"),
    ("？", "?"),
)
KEPT = (
    "Он ушёл, а она — нет…", "Иероглиф「死」значит «смерть».", "hello。", "【Дзынь! Опыт +3】", "(*^▽^*)", "«О „Сне“ — потом»", "",
)


FORMATTED = (
    ("**Он ушёл.**", "Он ушёл."),
    ("Он *очень* устал, __правда__.", "Он очень устал, правда."),
    ("# Глава 1. Ветер", "Глава 1. Ветер"),
    ("<p>Он <b>ушёл</b>.</p>", "Он ушёл."),
    ("Он ушёл,<br/>она тоже.", "Он ушёл,\nона тоже."),
    ("&laquo;Он&nbsp;ушёл&raquo; &#8212; она", "«Он\u00a0ушёл» — она"),
    ("Он ушёл.\\nОна осталась.", "Он ушёл.\nОна осталась."),
)


def translate(source, text, glossary=None):
    return _translations({"translations": [{"id": 1, "text": text}]},
                         [Piece(Unit(source, lambda value: None), source, True, True, 0, 0)], glossary or {}, {})


class FormattingTests(TestCase):
    def test_formatting_the_original_lacks_is_dropped(self):
        for text, expected in FORMATTED:
            with self.subTest(text=text):
                self.assertEqual(translate("他走了。", text), [expected])

    def test_signs_of_the_original_stay(self):
        for source, text in (("他打了**两个字。", "Он набрал **два слова**."), ("#今天的风#", "# Ветер сегодня"), ("a<b>c，对吧", "a<b>c, верно?"),
                             ("R&amp;D部", "Отдел R&amp;D"), ("路径C:\\new很长", "Путь C:\\new длинный")):
            with self.subTest(text=text):
                self.assertEqual(without_formatting(text, source), text)
        for text in ("2 * 3 * 4", "Он сказал: *", "№#5", "snake_case_name", "R&D и K&R", "5 < 6, 7 > 3", "* * *", "***"):
            with self.subTest(text=text):
                self.assertEqual(without_formatting(text, "他走了。"), text)

    def test_the_repairs_never_break_a_block(self):
        self.assertEqual(translate("他走了。", "Да &#x27e6;A1⟧ нет"), ["Да &#x27e6;A1⟧ нет"])


QUOTED = (
    ("“Пойдём”, — сказал он.", "«Пойдём», — сказал он."),
    ('"Пойдём", — сказал он.', "«Пойдём», — сказал он."),
    ('«Он сказал "да" и ушёл»', "«Он сказал „да“ и ушёл»"),
    ("“Он читал “Сон” вслух”", "«Он читал „Сон“ вслух»"),
    ('"Он читал "Сон" вслух"', "«Он читал „Сон“ вслух»"),
    ('"Он сказал: «да»"', "«Он сказал: „да“»"),
    ('⟦A1⟧"Да"⟦A2⟧ — “нет”', "⟦A1⟧«Да»⟦A2⟧ — «нет»"),
)


class QuotationTests(TestCase):
    def test_every_batch_quotes_alike(self):
        for text, expected in QUOTED:
            with self.subTest(text=text):
                self.assertEqual(russian_quotes(text), expected)
                self.assertEqual(russian_quotes(expected), expected)

    def test_unpaired_marks_and_foreign_quotations_stay(self):
        for text in ("“Hello, how are you?”", "“Да, — начал он", '5" экран', '«Да" и "нет»', "«Он читал «Сон» вслух»",
                     "он „сон“", "«да»", "‘да’"):
            with self.subTest(text=text):
                self.assertEqual(russian_quotes(text), text)

    def test_a_glossary_form_keeps_its_own_marks(self):
        self.assertEqual(translate("他进了龙门客栈。", 'Он вошёл в "Дракон".', {"龙门客栈": '"Дракон"'}), ['Он вошёл в "Дракон".'])
        self.assertEqual(translate("他进了客栈。", 'Он вошёл в "Дракон".', {"客栈": "постоялый двор"}), ["Он вошёл в «Дракон»."])


class TranslatorNoteTests(TestCase):
    def test_a_note_of_the_model_is_left_to_proofreading(self):
        def noted(source, text):
            notes = []
            unit = Unit(source, lambda value: None)
            _translations({"translations": [{"id": 1, "text": text}]}, [Piece(unit, source, True, True, 0, 0)], {}, {},
                          notes, True)
            return [reason for _, reason in notes]

        for text in ("Он ушёл (прим. перев.: игра слов).", "Он ушёл. Примечание переводчика: идиома.", "Да (прим. ред.)"):
            self.assertIn("примечание", noted("他走了。", text)[0], text)
        self.assertEqual(noted("他走了。", "Он принял это к сведению."), [])
        self.assertEqual(noted("（译注：此处为双关）", "(Прим. перев.: здесь игра слов)"), [])


class PunctuationTests(TestCase):
    def test_chinese_marks_become_russian(self):
        for text, expected in CASES:
            with self.subTest(text=text):
                self.assertEqual(russian_punctuation(text), expected)
                self.assertEqual(russian_punctuation(expected), expected)

    def test_russian_text_and_quoted_characters_stay(self):
        for text in KEPT:
            with self.subTest(text=text):
                self.assertEqual(russian_punctuation(text), text)

    def test_the_accepted_answer_is_already_clean(self):
        self.assertEqual(translate("他走了。", "Он ушёл。"), ["Он ушёл."])
        # A rendering from the user's glossary is published as the user wrote it.
        self.assertEqual(translate("甲：乙", "А：Б", {"甲：乙": "А：Б"}), ["А：Б"])


if __name__ == "__main__":
    from unittest import main
    main()
