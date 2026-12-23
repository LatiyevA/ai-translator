"""Splitting and context changes the user approved: some batches and context keys of cached books change."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import test_fixes_core as base
from ai_translator.config import parse_config
from ai_translator.formats import ANCHOR, Unit, read_book, read_chapters
from ai_translator.pipeline import Piece, Requests, _split, translate


def broken(text: str) -> Piece:
    """A block with a <br/> marker between its two lines."""
    marker = "⟦A1⟧"
    unit = Unit(text, lambda value: None, line_breaks=frozenset({marker}), markup_markers=frozenset({marker}))
    return Piece(unit, text, True, True, 0, 0)


class SplitTests(TestCase):
    def test_closing_quotes_stay_with_their_sentence(self):
        for quotes in ("”」", '"', "》"):
            with self.subTest(quotes=quotes):
                text = "甲" * 9 + "。" + quotes + "乙" * 10
                pieces = list(_split(text, 10))
                self.assertTrue(pieces[0].endswith("。" + quotes), pieces)
                self.assertFalse(pieces[1].startswith(tuple(quotes)), pieces)

    def run_context(self, groups, profile):
        backend = base.Scripted(lambda payload: {"translations": [
            {"id": block["id"], "text": "Шёл дождь." + "".join(ANCHOR.findall(block["text"]))}
            for block in payload["blocks"]]})
        with patch("ai_translator.pipeline.Codex", lambda timeout: backend):
            requests = Requests(self.enterContext(closing(sqlite3.connect(":memory:", check_same_thread=False))), parse_config(profile))
            translate(requests, groups, {}, False, lambda *args: None, breaks=frozenset({2}))
        return [payload for _, payload in backend.requests]

    def test_a_line_break_reads_as_a_space_in_the_context(self):
        payloads = self.run_context([[base.piece("雨。")], [broken("门开了⟦A1⟧风来了。")], [base.piece("雪。")]], "")
        self.assertEqual(payloads[0]["following"], "门开了 风来了。")
        self.assertEqual(payloads[2]["preceding_source"].splitlines()[-1], "门开了 风来了。")

    def test_the_following_context_has_no_trailing_space(self):
        payloads = self.run_context([[base.piece("雨。")], [base.piece("门" * 5), base.piece("风" * 5)]],
                                    "following_chars = 6")
        self.assertEqual(payloads[0]["following"], "门" * 5)


class TxtTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_only_carriage_returns_and_line_feeds_end_a_line(self):
        source = self.directory / "book.txt"
        source.write_text("他走了\u2028很远。\x0c她来了。\n第二段。\n", encoding="utf-8")
        texts = [unit.source for unit in read_book(source).sections[0]]
        self.assertEqual(texts, ["他走了\u2028很远。\x0c她来了。", "第二段。"])

    def test_a_number_broken_at_a_hard_wrap_is_joined(self):
        filler = "这是一段很长的文字用来让整本书看起来像是固定宽度折行"
        line = "他们说这件事发生在很久以前的那个冬天里共有20"
        line = "从前" * ((len(filler) - len(line)) // 2) + line
        rows = [line, "23人参加了那场聚会大家都很开心地笑着说着话呢"] + [filler] * 24
        source = self.directory / "wrapped.txt"
        source.write_text("\n".join(rows) + "\n", encoding="utf-8")
        first = read_book(source).sections[0][0].source
        self.assertIn("共有2023人", first)

    def test_headings_with_spaces_around_the_number_start_chapters(self):
        source = self.directory / "spaced.txt"
        source.write_text("第 1 章 开始\n他走了。\n第　2　章　结束\n她来了。\n", encoding="utf-8")
        self.assertEqual([chapter.title for chapter in read_chapters(source, None)], ["第 1 章 开始", "第　2　章　结束"])
