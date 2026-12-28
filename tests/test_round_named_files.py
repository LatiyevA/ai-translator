"""join takes the files of the chapters by name, also as a pattern that the shell did not open."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.joining import named_by


class NamedFilesTests(TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        for name, text in {"第10章 走.txt": "他走了十步。", "2 归来.txt": "他来了两次。", "第3章.txt": "第3章 雨\n下雨了。"}.items():
            (self.root / name).write_text(text + "\n", encoding="utf-8")

    def run_cli(self, *arguments: object) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = cli(list(map(str, arguments))) or 0
        return code, output.getvalue()

    def test_files_named_one_by_one_stand_by_their_numbers(self) -> None:
        book = self.root / "book.txt"
        code, _ = self.run_cli("join", self.root / "第10章 走.txt", self.root / "2 归来.txt", "-o", book)
        self.assertEqual(0, code)
        self.assertEqual(["第2章 归来", "他来了两次。", "第10章 走", "他走了十步。"], book.read_text(encoding="utf-8").split("\n")[0:2] + book.read_text(encoding="utf-8").split("\n")[3:5])

    def test_a_pattern_is_opened(self) -> None:
        self.assertEqual(["2 归来.txt", "第3章.txt", "第10章 走.txt"], [path.name for path in named_by([self.root / "*.txt"])])
        self.assertEqual([self.root / "*.epub"], named_by([self.root / "*.epub"]))
        code, output = self.run_cli("join", self.root / "第*.txt", "-o", self.root / "all.txt")
        self.assertEqual(0, code, output)
        self.assertIn("第10章", (self.root / "all.txt").read_text(encoding="utf-8"))

    def test_what_is_wrong_is_told(self) -> None:
        one, two = self.root / "2 归来.txt", self.root / "第3章.txt"
        for arguments, reason in (((one, two), "-o книга.txt"), ((one, self.root, "-o", self.root / "x.txt"), "Папку или архив укажите по одному"),
                                  ((one, self.root / "no.txt", "-o", self.root / "x.txt"), "не найден"), ((self.root / "no", ), "не найден")):
            with self.subTest(reason):
                code, output = self.run_cli("join", *arguments)
                self.assertNotEqual(0, code)
                self.assertIn(reason, output)
        code, output = self.run_cli("glossary", one, "-o", self.root / "names.pdf")
        self.assertIn(".json, .xlsx или .csv", output)
