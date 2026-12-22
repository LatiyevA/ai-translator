"""Round 171: the batches of one book set dialogue alike."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.tidy import uniform_dialogue

DASHES = [("“走吧。”", "— Идём.")] * 12


class DialogueTests(TestCase):
    def last(self, source, text, before=DASHES):
        sources, texts = zip(*before, (source, text))
        return uniform_dialogue(list(texts), list(sources))[-1]

    def test_quoted_lines_follow_the_dashes_of_the_book(self):
        for text, expected in (
            ("«Идём».", "— Идём."), ("«Идём!»", "— Идём!"), ("«Кто там?..»", "— Кто там?.."), ("«Кто там?»", "— Кто там?"),
            ("«Идём», — позвал он.", "— Идём, — позвал он."), ("«Идём!» — крикнул он и ушёл.", "— Идём! — крикнул он и ушёл."),
            ("«Идём…» — сказал он.", "— Идём… — сказал он."),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.last("“走吧。”他说。", text), expected)

    def test_other_quotations_stay(self):
        for source, text in (
            ("“走吧。”他想。", "«Идём», — подумал он."), ("“走吧。”他说，“快点。”", "«Идём, — сказал он. — Быстрее»."),
            ("《雪夜》很好看。", "«Снежная ночь» хороша."), ("“走吧。”", "«Идём ⟦A1⟧сейчас⟦A2⟧»."), ("他说：“走吧。”", "«Идём», — сказал он."),
            ("“英雄”，响亮的词。", "«Герой», — громкое слово."), ("“走吧。”他说。", "«Идём» — сказал он."),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.last(source, text), text)

    def test_a_book_with_quotation_marks_or_without_a_rule_keeps_them(self):
        for before in ([("“走吧。”", "«Идём».")] * 12, DASHES[:5], [*DASHES, *[("“走吧。”", "«Идём».")] * 5]):
            self.assertEqual(self.last("“走吧。”", "«Пора».", before), "«Пора».")
