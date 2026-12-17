"""Round 28: a line break in an answer keeps a TXT paragraph on its line, and the parallel message counts chapters."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import re
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage

from test_fixes_formats import write_epub, xhtml

HAN = re.compile(r"[㐀-鿿]")
SYLLABLES = "бвгдзклмнпрстфхцчшщ"
VOWELS = "аеиоуыэюя"
ANSWERS = {"哈利推开门。": "Гарри толкнул\nдверь.", "赫敏笑了。": "Гермиона\n  улыбнулась."}


def russian(text: str) -> str:
    def syllable(match):
        code = ord(match[0])
        return SYLLABLES[code % 19] + VOWELS[(code // 19) % 9] + SYLLABLES[(code // 171) % 19] + " "
    return HAN.sub(syllable, text).replace("。", ". ").replace("，", ", ").strip()


class Backend:
    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        return {"translations": [{"id": block["id"], "text": ANSWERS.get(block["text"], russian(block["text"]))}
                                 for block in payload["blocks"]]}


class Base(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def run_command(self, book: Path, *arguments):
        stdout = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
                redirect_stdout(stdout), redirect_stderr(io.StringIO()) as stderr:
            status = cli([arguments[0], "--json-events", "--no-auto-glossary", *arguments[1:], str(book)])
        self.assertEqual(status, 0, stderr.getvalue())
        return [json.loads(line) for line in (stdout.getvalue() + stderr.getvalue()).splitlines()
                if line.startswith("{")]


class TxtLineTests(Base):
    def test_a_line_break_in_an_answer_keeps_the_paragraph_on_its_line(self):
        book = self.folder / "book.txt"
        book.write_bytes("　　哈利推开门。\r\n\r\n　　赫敏笑了。\r\n".encode("utf-8"))
        output = self.folder / "out.txt"
        self.run_command(book, "translate", "-o", str(output))
        self.assertEqual(output.read_bytes().decode("utf-8"),
                         "　　Гарри толкнул дверь.\r\n\r\n　　Гермиона улыбнулась.\r\n")

    def test_a_sample_pair_keeps_two_lines(self):
        book = self.folder / "book.txt"
        book.write_text("哈利推开门。\n\n赫敏笑了。\n", encoding="utf-8")
        output = self.folder / "sample.txt"
        self.run_command(book, "sample", "-o", str(output))
        self.assertEqual(output.read_text(encoding="utf-8"),
                         "哈利推开门。\nГарри толкнул дверь.\n\n赫敏笑了。\nГермиона улыбнулась.\n")


class LaneMessageTests(Base):
    def test_the_book_title_is_not_counted_as_a_chapter(self):
        numbers = "一二三"
        chapters = [(f"c{index}.xhtml", xhtml(f"<h1>第{number}章</h1><p>哈利推开门。</p>"))
                    for index, number in enumerate(numbers)]
        book = self.folder / "book.epub"
        write_epub(book, chapters)
        events = self.run_command(book, "translate", "--parallel", "4", "-o", str(self.folder / "out.epub"))
        message = next(event for event in events if event["event"] == "parallel")["message"]
        # The title is not a chapter, but its lane runs beside them, so the threads count it.
        self.assertEqual(message, "Глав для одновременного перевода: 3, потоков: 4.")

    def test_a_sample_that_asks_for_more_batches_than_the_book_has_still_runs(self):
        book = self.folder / "book.txt"
        book.write_text("哈利推开门。\n\n赫敏笑了。\n", encoding="utf-8")
        events = self.run_command(book, "sample", "--parallel", "3", "--batches", "9",
                                  "-o", str(self.folder / "sample.txt"))
        message = next(event for event in events if event["event"] == "parallel")["message"]
        self.assertEqual(message, "Границы глав не найдены. Перевод идёт последовательно.")
