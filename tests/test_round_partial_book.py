"""translate --partial saves the finished part of a book from the cache, without a single request."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.pipeline import open_state
from ai_translator.provider import Usage

from test_fixes_formats import write_epub, xhtml


class Backend:
    def __init__(self):
        self.usage = Usage()
        self.asked = 0

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        self.asked += 1
        if "entries" in schema["properties"]:
            return {"entries": []}
        return {"translations": [{"id": block["id"], "text": f"Перевод {NAMES.get(block['text'].strip('。')[-1:], 'названия')}"}
                                 for block in json.loads(data)["blocks"]]}


NAMES = {"甲": "первой строки", "乙": "второй строки", "丙": "третьей строки"}


class PartialBookTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.directory = Path(self.folder.name)
        self.book = self.directory / "book.txt"
        # Each paragraph fills a batch of its own.
        self.book.write_text("\n".join("他说" + "。" * 395 + name for name in "甲乙丙") + "\n", encoding="utf-8")
        self.config = self.directory / "config.toml"
        self.config.write_text("batch_chars = 400\n", encoding="utf-8")
        self.output = self.directory / "book.part.ru.txt"
        self.backend = Backend()

    def run_cli(self, *arguments, book=None):
        text = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: self.backend), \
                redirect_stdout(text), redirect_stderr(text):
            status = cli(["translate", "--no-auto-glossary", "--config", str(self.config), *arguments, str(book or self.book)])
        return status, text.getvalue()

    def test_the_finished_part_is_saved_and_the_rest_stays_chinese(self):
        self.assertEqual(self.run_cli("--max-calls", "2")[0], 3)
        asked = self.backend.asked
        # The cache is only read, so it works while another run holds the same cache.
        with open_state(self.directory / ".book.txt.ai-translator.sqlite3"):
            status, text = self.run_cli("--partial")
        self.assertEqual((status, self.backend.asked), (0, asked), text)
        self.assertIn("Готовых пакетов: 2 из 3. Остальной текст оставлен на китайском.", text)
        lines = self.output.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[:2], ["Перевод первой строки", "Перевод второй строки"])
        self.assertTrue(lines[2].endswith("丙"))
        # The part never takes the finished book's name, and is replaced only when asked.
        self.assertFalse((self.directory / "book.ru.txt").exists())
        self.assertEqual(self.run_cli("--partial")[0], 1)
        self.assertEqual(self.run_cli()[0], 0)
        status, text = self.run_cli("--partial", "--force")
        self.assertEqual((status, self.output.read_bytes()), (0, (self.directory / "book.ru.txt").read_bytes()))
        self.assertIn("Готовых пакетов: 3 из 3.\n", text)

    def test_nothing_is_written_without_finished_batches(self):
        for arguments in ((), ("--edit",)):
            with self.subTest(arguments):
                status, text = self.run_cli("--partial", *arguments)
                self.assertEqual(status, 0)
                self.assertIn("нет готовых пакетов", text)
            # After the first pass the cache holds drafts only, so an edited book has nothing finished yet.
            self.run_cli("--max-calls", "1")
        self.assertFalse(self.output.exists())

    def test_the_finished_part_is_proofread(self):
        with patch.dict(NAMES, {"乙": "второй второй строки"}):
            self.assertEqual(self.run_cli("--max-calls", "2")[0], 3)
            status, text = self.run_cli("--partial", "--proofreading")
            self.assertEqual(status, 0, text)
            self.assertRegex(text, r"Вычитка: замечаний \d+, стоит проверить \d+.*\.\n")
            self.assertNotIn("сверено частей", text)
            self.assertIn("1/2/1 · перевод\n    ", text)
            self.assertNotIn("1/3/1", text)
            # The report of the whole book is the same with the flag and without it.
            whole = self.run_cli("--proofreading")[1]
            self.assertEqual(self.run_cli("--partial", "--force", "--proofreading")[1].partition("Вычитка:")[2], whole.partition("Вычитка:")[2])

    def test_options_that_write_are_refused(self):
        for arguments in (("--mend",), ("--proofreading", "--save-doubts", "d.txt"), ("--max-total-calls", "5"), ("--save-glossary", "g.json")):
            with self.subTest(arguments):
                self.assertEqual(self.run_cli("--partial", *arguments)[0], 2)

    def test_parallel_chapters_each_give_their_finished_batches(self):
        self.book.write_text("".join(f"第{number}章\n他说{'。' * 390}{name}\n他说{'。' * 390}乙\n"
                                     for number, name in (("一", "甲"), ("二", "丙"))), encoding="utf-8")
        self.assertEqual(self.run_cli("--parallel", "2", "--max-calls", "3")[0], 3)
        status, text = self.run_cli("--parallel", "2", "--partial")
        self.assertEqual(status, 0)
        self.assertIn("Готовых пакетов: 3 из 4.", text)
        self.assertEqual(self.output.read_text(encoding="utf-8").count("Перевод"), 5)

    def test_an_epub_stays_a_valid_book(self):
        book = self.directory / "book.epub"
        write_epub(book, [("one.xhtml", xhtml(f"<p>他说{'。' * 390}甲</p><p>他说{'。' * 390}乙</p>"))])
        self.assertEqual(self.run_cli("--max-calls", "2", book=book)[0], 3)
        status, text = self.run_cli("--partial", book=book)
        self.assertEqual(status, 0, text)
        with zipfile.ZipFile(self.directory / "book.part.ru.epub") as archive:
            self.assertIsNone(archive.testzip())
            pages = "".join(archive.read(name).decode() for name in archive.namelist() if name.endswith("html"))
        self.assertIn("Перевод первой строки", pages)
        self.assertIn("第1章 标题", pages)
