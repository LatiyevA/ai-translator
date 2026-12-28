"""Round 43: a GB18030 or Big5 TXT cut short still opens, a closing mark after markup joins without a space, and
the glossary command on a book with no Chinese text says what it saved."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator.cli import main as cli
from ai_translator.txt_reading import read_txt_document
from ai_translator.pipeline import _join_parts

from test_translator import FakeCodex

TEXT = "第一章 雨夜\n哈利轻轻地推开了门。\n她笑了\n"
TRADITIONAL = "第一章 雨夜\n哈利輕輕地推開了門。\n她笑了\n"


class CutShortTxtTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_a_legacy_chinese_txt_cut_inside_its_last_character_still_opens(self):
        for codec, expected, text in (("gb18030", "gb18030", TEXT), ("big5", "cp950", TRADITIONAL)):
            with self.subTest(codec=codec):
                data = text.rstrip("\n").encode(codec)
                path = self.directory / f"{codec}.txt"
                path.write_bytes(data[:-1])
                document = read_txt_document(path)
                self.assertEqual(document.encoding, expected)
                # Only the character cut in half is lost.
                self.assertEqual("".join(document.lines), text.rstrip("\n")[:-1])

    def test_damage_in_the_middle_is_still_refused(self):
        data = TEXT.encode("gb18030")
        path = self.directory / "damaged.txt"
        path.write_bytes(data[:10] + b"\xff\xff\x80" + data[10:])
        with self.assertRaisesRegex(ValueError, "кодировку"):
            read_txt_document(path)


class JoinTests(TestCase):
    def test_a_closing_mark_after_a_markup_marker_joins_without_a_space(self):
        self.assertEqual(_join_parts(["«Он ушёл.", "⟦A2⟧» — сказала она."]), "«Он ушёл.⟦A2⟧» — сказала она.")
        self.assertEqual(_join_parts(["Он ушёл", "⟦A2⟧⟦A3⟧, и всё."]), "Он ушёл⟦A2⟧⟦A3⟧, и всё.")
        # A part that opens with markup and a word is still a new sentence.
        self.assertEqual(_join_parts(["Он ушёл.", "⟦A4⟧Она осталась."]), "Он ушёл. ⟦A4⟧Она осталась.")


class EmptyGlossaryTests(TestCase):
    def test_the_glossary_command_on_a_book_without_chinese_does_not_mention_a_book(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "empty.txt"
            source.write_text("Hello\nWorld\n", encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch("ai_translator.pipeline.Codex", FakeCodex), redirect_stdout(stdout), redirect_stderr(stderr):
                status = cli(["glossary", str(source), "--json-events"])
            self.assertEqual(status, 0, stderr.getvalue())
            notices = [event["message"] for line in stdout.getvalue().splitlines()
                       if (event := json.loads(line))["event"] == "notice"]
            self.assertEqual(notices, ["Китайский текст для обработки не найден. Глоссарий сохранён без новых терминов."])
