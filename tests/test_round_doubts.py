"""Round 155: the proofreading report points at speech and questions that the translation has lost."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.formats import Unit
from ai_translator.pipeline import Piece, _doubts, _translations


class DoubtTests(TestCase):
    def test_lost_speech_and_questions(self):
        for source, translation, count in (
            ("“走吧。”", "Идём.", 1), ("他说：“走吧。”", "Он позвал её с собой.", 1), ("“你去吗？”", "Ты пойдёшь.", 2),
            ("你去吗？", "Ты, наверное, пойдёшь.", 1),
        ):
            with self.subTest(source=source):
                self.assertEqual(len(list(_doubts(source, translation))), count)

    def test_a_faithful_translation_is_not_mentioned(self):
        for source, translation in (
            ("“走吧。”", "— Идём."), ("“走吧。”", "«Идём»."), ("“走吧。”", "- Идём."), ("他说：“你去吗？”", "— Ты пойдёшь? — спросил он."),
            ("你去吗？", "Пойдёшь?!"), ("他读过《雪夜》。", "Он читал «Снежную ночь»."), ("所谓“英雄”，不过如此。", "Таковы они, так называемые герои."),
        ):
            with self.subTest(source=source):
                self.assertEqual(list(_doubts(source, translation)), [])

    def test_the_note_is_made_only_for_the_report(self):
        unit = Unit("“走吧。”", lambda text: None)
        response = {"translations": [{"id": 1, "text": "Идём."}]}
        for wanted in (True, False):
            notes = []
            _translations(response, [Piece(unit, unit.source, True, True, 0, 0)], notes=notes, check_numbers=wanted)
            self.assertEqual(len(notes), wanted)
