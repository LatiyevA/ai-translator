"""TXT books: number gaps across volume lines and inside 第一卷 第五章, a GB18030 file with one damaged byte."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book
from ai_translator.txt_structure import txt_number_gaps


class TxtGapTests(TestCase):
    def test_a_volume_line_does_not_hide_a_missing_chapter(self):
        self.assertEqual(txt_number_gaps({1: "第一章", 10: "第二章", 20: "第二卷 风云", 30: "第四章"}), [(30, 2, 4)])

    def test_the_chapter_inside_a_volume_title_is_read(self):
        self.assertEqual(txt_number_gaps({1: "第一卷 第一章", 10: "第一卷 第二章", 20: "第一卷 第五章 风起"}),
                         [(20, 2, 5)])

    def test_a_new_volume_starting_its_chapters_again_is_no_gap(self):
        self.assertEqual(txt_number_gaps({1: "第一卷 第一章", 10: "第一卷 第二章", 20: "第二卷 第一章"}), [])


class DamagedGbTests(TestCase):
    def test_a_gb18030_book_with_one_bad_byte_is_named_as_damaged(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "book.txt"
            data = ("第一章 风起\n" + "他走了很远，她来了。\n" * 200).encode("gb18030")
            path.write_bytes(data[:300] + b"\x80" + data[300:1500])
            with self.assertRaisesRegex(ValueError, "TXT похож на GB18030, но повреждён: недопустимые байты на позиции "
                                                    r"[0-9]+ \(повреждённых мест: 1\)"):
                read_book(path)
