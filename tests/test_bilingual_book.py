"""A book with its translation beside it: it is told before a paid request, and its Chinese can be left out."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.checking import read_original, read_translation
from ai_translator.cli import main
from ai_translator.formats import read_book
from ai_translator.languages import translated_beside
from ai_translator.ready import read_ready

PAIRS = [("第1章 路", "Глава 1. Дорога"), *[(f"他在第{number}天回到了家里，看见母亲还在等他。", f"На {number}-й день он вернулся домой и увидел, что мать всё ещё ждёт его.") for number in range(2, 20)]]


class BilingualBookTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.both, self.chinese = self.folder / "both.txt", self.folder / "zh.txt"
        self.both.write_text("\n".join(line for pair in PAIRS for line in pair), encoding="utf-8")
        self.chinese.write_text("\n".join(source for source, _ in PAIRS), encoding="utf-8")

    def run_cli(self, *arguments, code=0):
        with redirect_stdout(output := StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main([str(argument) for argument in arguments]), code)
        return [json.loads(line) for line in output.getvalue().splitlines() if line.startswith("{")]

    def test_only_the_translation_stays(self):
        for kind in (".epub", ".fb2", ".docx"):
            with self.subTest(kind):
                self.run_cli("unite", self.both, "-o", both := self.folder / f"both{kind}", "--force")
                events = self.run_cli("unite", both, "-o", russian := self.folder / "ru.txt", "--without-original", "--force", "--json-events")
                self.assertEqual(next(event["paragraphs"] for event in events if event["event"] == "original_left_out"), len(PAIRS))
                self.assertEqual([item.text for item in read_translation(russian)][-len(PAIRS):], [text for _, text in PAIRS])

    def test_a_book_without_a_translation(self):
        self.run_cli("unite", self.chinese, "-o", target := self.folder / "ru.txt", "--without-original", code=1)
        self.assertFalse(target.exists())

    def test_told_before_a_request(self):
        for path, told in ((self.both, True), (self.chinese, False)):
            with self.subTest(path.name):
                self.assertEqual(any(event["event"] == "bilingual_book" for event in self.run_cli("inspect", path, "--json-events")), told)
        self.run_cli("unite", self.both, "-o", epub := self.folder / "both.epub")
        self.assertTrue(translated_beside(epub))
        self.both.write_bytes("\n".join(line for pair in PAIRS for line in pair).encode("gb18030"))
        self.assertTrue(translated_beside(self.both))
        self.chinese.write_text("第一章\n" + "他说了一句话就走了。" * 40 + "\nСпасибо", encoding="utf-16")
        self.assertFalse(translated_beside(self.chinese))
        self.assertFalse(translated_beside(self.folder / "none.txt"))

    def test_ready_translation_of_a_bilingual_book(self):
        units = [unit for section in read_book(self.both).sections for unit in section]
        self.assertEqual(len(read_original(self.both)), len(PAIRS))
        self.assertEqual(sorted(read_ready(self.both, self.both, units, None, {}).texts.values()), sorted(text for _, text in PAIRS))
