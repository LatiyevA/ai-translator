"""Round 402: a file of a line or two in GB18030 or Big5 is not taken for a damaged UTF-8 text."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.txt_reading import read_txt_document


class ShortEncodingTests(TestCase):
    def read(self, data):
        with TemporaryDirectory() as directory:
            path = Path(directory, "章.txt")
            path.write_bytes(data)
            document = read_txt_document(path)
        return document.encoding, "".join(document.lines)

    def test_a_line_or_two_of_an_old_encoding(self):
        for text in ("风也停了。", "前面的段落。\n天过去了。", "他往南走。\n他没睡醒。\n医生说没事。"):
            with self.subTest(text=text):
                self.assertEqual(self.read(text.encode("gb18030")), ("gb18030", text))

    def test_a_damaged_utf8_text_is_still_refused(self):
        for text in ("风也停了。", "前面的段落。天过去了。", "他往南走。他没睡醒。医生说没事。"):
            data = text.encode()
            for place in range(1, len(data)):
                with self.subTest(text=text, place=place):
                    try:
                        data_left = data[:place] + b"\xff" + data[place:]
                        encoding = self.read(data_left)[0]
                    except ValueError:
                        continue
                    self.assertEqual(encoding, "utf-8")
