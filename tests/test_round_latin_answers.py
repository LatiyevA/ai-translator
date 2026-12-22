"""Answers with Latin names, full-width Latin in the original, and a required name split by markup."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.formats import Unit
from ai_translator.pipeline import InvalidAnswer, Piece, _translations


def piece(text: str, markers: frozenset[str] = frozenset()) -> Piece:
    return Piece(Unit(text, lambda value: None, markup_markers=markers), text, True, True, 0, 0)


def answer(*texts: str) -> dict:
    return {"translations": [{"id": index, "text": text} for index, text in enumerate(texts, 1)]}


class LatinAnswerTests(TestCase):
    def test_names_and_titles_kept_in_latin_letters_are_accepted(self):
        for source, text in (("他打开了微软办公软件。", "Он открыл Microsoft Office."),
                             ("他在纽约时报工作。", "Он работал в The New York Times."),
                             ("他唱起了《昨日重现》。", "Он запел «Yesterday Once More».")):
            with self.subTest(source=source):
                self.assertEqual(_translations(answer(text), [piece(source)]), [text])

    def test_a_sentence_in_english_is_still_refused(self):
        with self.assertRaisesRegex(InvalidAnswer, "связный русский текст"):
            _translations(answer("Он сказал: «i do not know what you are talking about at all»."),
                          [piece("他说：“我不知道你在说什么。”")])

    def test_full_width_latin_in_the_original_counts_as_latin(self):
        source = "屏幕上显示着“ＧＡＭＥ　ＯＶＥＲ，ＴＲＹ　ＡＧＡＩＮ”。"
        text = "На экране горело «GAME OVER, TRY AGAIN»."
        self.assertEqual(_translations(answer(text), [piece(source)]), [text])

    def test_a_required_name_split_by_markup_is_found(self):
        strict = {"哈利波特": {"ru": "Гарри Поттер", "forms": []}}
        group = [piece("哈利⟦A1⟧波特", frozenset({"⟦A1⟧"}))]
        self.assertEqual(_translations(answer("Гарри⟦A1⟧Поттер"), group, strict=strict), ["Гарри⟦A1⟧Поттер"])
        with self.assertRaisesRegex(InvalidAnswer, "пропущена форма"):
            _translations(answer("Гарри⟦A1⟧Уизли"), group, strict=strict)
