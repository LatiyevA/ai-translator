"""Round 44: pseudo-codecs are refused as book encodings, and --list-chapters checks --parallel like other runs."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.errors import text_codec


class CodecAndParallelTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name).resolve() / "Book.txt"
        self.source.write_text("第一章\n哈利来了。\n第二章\n他走了。\n", encoding="utf-8")

    def invoke(self, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(list(map(str, args)))
        self.assertEqual(status, expected, stderr.getvalue() or stdout.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def test_pseudo_codecs_are_not_text_encodings(self):
        for name in ("undefined", "unicode_escape", "raw_unicode_escape", "charmap", "idna", "punycode"):
            with self.subTest(name), self.assertRaisesRegex(ValueError, "не является текстовой кодировкой"):
                text_codec(name)
        self.assertEqual(text_codec("GB18030"), "gb18030")

    def test_translate_refuses_unicode_escape_instead_of_reading_noise(self):
        _, stderr = self.invoke("translate", self.source, "--no-auto-glossary", "--encoding=unicode_escape",
                                expected=1)
        self.assertIn("не является текстовой кодировкой", stderr)

    def test_list_chapters_checks_the_parallel_range(self):
        _, stderr = self.invoke("inspect", self.source, "--list-chapters", "--parallel", "0", expected=2)
        self.assertIn("--parallel должен быть от 1 до", stderr)
        stdout, _ = self.invoke("inspect", self.source, "--list-chapters", "--parallel", "2")
        self.assertIn("1", stdout)
