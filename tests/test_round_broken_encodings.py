"""TXT files that lost their encoding on the way: without the mark, read in a wrong one, or put together from two."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.formats import read_book

TEXT = "第一章 初见\r\n　　他走了很久，天黑了。“谁？”她问。\r\n　　她来了。\r\n"
WANTED = ["第一章 初见", "他走了很久，天黑了。“谁？”她问。", "她来了。"]


class BrokenEncodingTests(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()), "book.txt")

    def sources(self, data):
        self.path.write_bytes(data)
        return [unit.source for unit in read_book(self.path).sections[0]]

    def test_the_text_is_found(self):
        for name, data in (
            ("UTF-16 without its mark", TEXT.encode("utf-16-le")), ("the other UTF-16", TEXT.encode("utf-16-be")),
            ("cut short", TEXT.encode("utf-16-le") + b"\x16"), ("UTF-8 read as Latin", TEXT.encode().decode("latin-1").encode()),
            ("GBK read as Latin", TEXT.encode("gbk").decode("latin-1").encode()),
            ("GBK read as Windows", "他走了。\n天黑了。\n".encode("gbk").decode("cp1252").encode()),
        ):
            with self.subTest(name):
                self.assertEqual(self.sources(data), ["他走了。", "天黑了。"] if "Windows" in name else WANTED)

    def test_a_file_put_together_from_two_encodings(self):
        self.assertEqual(self.sources((TEXT * 5).encode() + (TEXT * 5).encode("gbk")), WANTED * 10)
        self.assertEqual(self.sources((TEXT * 5).encode("gbk") + (TEXT * 5).encode()), WANTED * 10)

    def test_a_text_that_only_looks_so_stays(self):
        for text in ("Ça a été très élevé, déjà là-bas où l’été naît.\n" * 5, "Он ушёл далеко.\n", "a\0b\n他走了。\n"):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual([unit.source for unit in read_book(self.path).sections[0]], ["他走了。"] if "他" in text else [])

    def test_a_few_lost_characters_do_not_stop_a_book(self):
        for encoding in ("utf-8", "gb18030"):
            with self.subTest(encoding):
                data = (TEXT * 60).encode(encoding)
                place = data.index("走".encode(encoding), 1000)
                self.path.write_bytes(data[:place] + b"\xff" + data[place + 1:])
                self.assertEqual(len(read_book(self.path).sections[0]), 180)
                output = io.StringIO()
                with redirect_stdout(output), redirect_stderr(output):
                    self.assertEqual(cli(["inspect", str(self.path)]) or 0, 0)
                self.assertIn("Не читается знаков в тексте: ", output.getvalue())
                self.path.write_bytes(data[:place] + (b"\xff" + "雪".encode(encoding)) * 100 + data[place + 1:])
                with self.assertRaisesRegex(ValueError, "повреждён|не UTF-8"):
                    read_book(self.path)
