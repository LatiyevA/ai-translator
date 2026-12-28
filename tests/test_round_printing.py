"""Round 490: a finished book as a PDF for printing."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import os
import re
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf, skipUnless
from unittest.mock import patch

from ai_translator.cli import main as cli
from ai_translator.ebook import Novel, Original, Picture, Section, writer
from ai_translator.pdf import pdf_lines
from ai_translator.printing import can_print
from test_round_pictures import COVER, LAKE

LINE = "Он вошёл в комнату и увидел, что лампа ещё горит, хотя за окном давно рассвело. "
BOOK = Novel("Снег", "Линь Моу", [
    Section("", 0, ["Посвящается зиме."]),
    Section("Том 1. Крепость", 1, []),
    Section("Глава 1. Снег", 2, ["Он прошёл десять ли\uf8f01\uf8f1.", "— Кто здесь?", "", LINE * 40, Original("他走了。"), Picture("озеро", LAKE), "Конец главы."]),
    Section("Глава 2. Ночь", 2, ["Стемнело."]),
    Section("Том 2. Гора", 1, ["Рассвело."]),
], datetime(2026, 1, 2, tzinfo=timezone.utc), COVER, {1: "Ли — около 500 метров."})


@skipUnless(can_print(), "PDF нужен Qt")
class PrintingTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    @skipIf(sys.platform == "win32", "Без экрана у Qt в Windows нет шрифтов")
    def test_the_whole_text_is_printed_in_order(self):
        path = self.folder / "снег.pdf"
        writer(path, lambda name: BOOK)(path)
        from PySide6.QtGui import QFontDatabase

        if not QFontDatabase.families():
            self.skipTest("На этом компьютере нет шрифтов")
        text = " ".join(" ".join(pdf_lines(path)).replace("\u00a0", " ").split())
        place = 0
        for part in ("Линь Моу", "Снег", "Посвящается зиме.", "Том 1. Крепость", "Глава 1. Снег", "десять ли", "— Кто здесь?", LINE.strip(), "Конец главы.",
                     "Глава 2. Ночь", "Стемнело.", "около 500 метров.", "Том 2. Гора", "Рассвело."):
            with self.subTest(part):
                found = text.find(part, place)
                self.assertGreaterEqual(found, 0, text[place:place + 300])
                place = found + len(part)
        self.assertEqual(text.count(LINE.strip()), 40)
        # The contents at the end are for a reader of paper.
        self.assertNotIn("Содержание", text)
        pages = len(re.findall(rb"/Type /Page\b", path.read_bytes()))
        self.assertGreaterEqual(pages, 7)

    def test_a_book_becomes_a_pdf_in_the_command(self):
        source, target = self.folder / "книга.txt", self.folder / "книга.pdf"
        source.write_text("Снег\n\nГлава 1\n\nОн вошёл.\n\nГлава 2\n\nОна ушла.\n", encoding="utf-8")
        # As a reader runs it, with the screen or without.
        environment = {name: value for name, value in os.environ.items() if name != "QT_QPA_PLATFORM"}
        done = subprocess.run([sys.executable, "-m", "ai_translator.cli", "unite", str(source), "-o", str(target)], env=environment, capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        self.assertEqual(pdf_lines(target), ["книга", "Снег", "Глава 1", "Он вошёл.", "Глава 2", "Она ушла."])

    def test_without_qt_it_is_said_before_anything_is_paid(self):
        source = self.folder / "книга.txt"
        source.write_text("第一章\n他走了。\n", encoding="utf-8")
        for arguments in (["translate", str(source), "-o", str(self.folder / "a.pdf")], ["unite", str(source), "-o", str(self.folder / "a.pdf")]):
            output = io.StringIO()
            with patch("ai_translator.cli.can_print", lambda: False), redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(cli(arguments), 2)
            self.assertIn("uv sync --extra desktop", output.getvalue())

    def test_the_pdf_that_is_translated_is_not_written_over(self):
        path = self.folder / "книга.pdf"
        writer(path, lambda name: Novel("雪", "", [Section("第一章", 1, ["他走了很久，雪还在下。"])], BOOK.moment))(path)
        data = path.read_bytes()
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertNotEqual(cli(["translate", str(path), "-o", str(path), "--force"]), 0)
        self.assertEqual(path.read_bytes(), data)
