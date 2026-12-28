"""Round 428: a TXT in HZ, and a UTF-16 text of one line without its mark."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.txt_reading import read_txt_document

BOOK = "第一章 雪\n他推开了门。\nHello ~ 外面下着大雪。\n"


class OldEncodingTests(TestCase):
    def read(self, data, encoding=None):
        with TemporaryDirectory() as folder:
            path = Path(folder, "book.txt")
            path.write_bytes(data)
            document = read_txt_document(path, encoding)
            return document.encoding, "".join(document.lines)

    def test_the_seven_bits_of_the_newsgroups(self):
        self.assertEqual(self.read(BOOK.encode("hz")), ("hz", BOOK))
        self.assertEqual(self.read(BOOK.encode("hz"), "hz"), ("hz", BOOK))
        # Such signs in a usual text mean nothing.
        for text in ("Hello ~{world~}\n", "他说~{好~}。\n", "~{\n"):
            self.assertEqual(self.read(text.encode()), ("utf-8", text))

    def test_one_line_of_utf16(self):
        for line in ("他推开了门，外面下着大雪。", "“谁？”他问道。没有人回答。"):
            for encoding in ("utf-16-le", "utf-16-be"):
                self.assertEqual(self.read(line.encode(encoding)), (encoding, line))
            for encoding in ("utf-8", "gb18030"):
                self.assertEqual(self.read(line.encode(encoding)), (encoding, line))
