"""Chinese punctuation that a model leaves in a Russian translation becomes Russian in the book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.formats import Unit
from ai_translator.pipeline import Piece, _translations
from ai_translator.punctuation import russian_punctuation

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
        def translate(source, text, glossary=None):
            unit = Unit(source, lambda value: None)
            return _translations({"translations": [{"id": 1, "text": text}]},
                                 [Piece(unit, source, True, True, 0, 0)], glossary or {}, {})

        self.assertEqual(translate("他走了。", "Он ушёл。"), ["Он ушёл."])
        # A rendering from the user's glossary is published as the user wrote it.
        self.assertEqual(translate("甲：乙", "А：Б", {"甲：乙": "А：Б"}), ["А：Б"])


if __name__ == "__main__":
    from unittest import main
    main()
