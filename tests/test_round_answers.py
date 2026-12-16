"""Regression tests for the answer checks and contents fixes of the December 16 review round 26."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree
from test_fixes_formats import write_epub, xhtml

from ai_translator.formats import Unit, read_book
from ai_translator.numerals import numeric_contradiction
from ai_translator.pipeline import InvalidAnswer, Piece, _translations


def piece(text: str) -> Piece:
    return Piece(Unit(text, lambda value: None), text, True, True, 0, 0)


def check(*pairs: tuple[str, str]) -> list[str]:
    return _translations({"translations": [{"id": index, "text": text} for index, (_, text) in enumerate(pairs, 1)]},
                         [piece(source) for source, _ in pairs])


class WordedNumberTests(TestCase):
    def test_a_wrong_number_beside_words_is_sent_back(self):
        for source, translation in (("第十二章", "Глава 13"), ("二〇二三年十月一日", "1 октября 2032 года"),
                                    ("下午三点", "16:00 дня"), ("百分之五十", "60 процентов"),
                                    ("三十五", "36 человек"), ("第十二章 风起", "Глава 13. Поднимается ветер"),
                                    ("三点五", "3,3 балла"), ("第十二章 风起", "Глава 13. Сотня лет назад")):
            with self.subTest(source=source), self.assertRaisesRegex(InvalidAnswer, "не соответствуют оригиналу"):
                check((source, translation))

    def test_the_right_number_beside_words_is_accepted(self):
        for source, translation in (("第十二章", "Глава 12"), ("二〇二三年十月一日", "1 октября 2023 года"),
                                    ("下午三点", "3 часа дня"), ("下午三点", "15:00 дня"), ("晚上十二点", "12 ночи"),
                                    ("百分之五十", "50 процентов"), ("三点五", "3,5 балла"), ("一百二", "120 человек"),
                                    ("第十二章 风起", "Глава 12. Поднимается ветер"), ("第十二章 风起", "Глава двенадцатая"),
                                    ("第二章 2046", "Глава 2. 2046")):
            with self.subTest(source=source, translation=translation):
                self.assertEqual(check((source, translation)), [translation])

    def test_a_number_scaled_by_a_word_is_not_judged(self):
        self.assertFalse(numeric_contradiction("一万", "10 тысяч"))
        self.assertFalse(numeric_contradiction("一百五十万", "1,5 млн"))

    def test_a_sentence_that_starts_with_a_chapter_is_not_a_heading(self):
        self.assertFalse(numeric_contradiction("第二章里他才明白了一切。后来他三次回到这里。", "Во второй главе он понял всё, 3 раза"))


class RepeatedLineTests(TestCase):
    def test_lines_that_differ_by_a_filler_word_may_share_a_translation(self):
        for first, second, same in (
                ("他摇了摇头，说他不知道这件事情。", "他摇了摇头，说他不知这件事情。", "Он покачал головой и сказал, что не знает об этом."),
                ("她看着窗外，什么也没说，只是叹气。", "她看着窗外，什么都没说，只是叹气。", "Она смотрела в окно, ничего не сказала и только вздохнула."),
                ("他笑着说：“今天天气真好啊。”", "他笑着说道：“今天天气真好啊。”", "Он с улыбкой сказал: «Какая сегодня хорошая погода»."),
        ):
            with self.subTest(first=first):
                self.assertEqual(check((first, same), (second, same)), [same, same])

    def test_a_road_is_not_a_filler_word(self):
        same = "Он долго шёл по широкой дороге домой один."
        with self.assertRaisesRegex(InvalidAnswer, "одинаковый перевод"):
            check(("他一个人沿着大道走了很久才回家。", same), ("他一个人沿着大走了很久才回家。", same))


class ExclamationTests(TestCase):
    def test_a_long_run_of_one_cry_may_stay_short(self):
        self.assertEqual(check(("啊啊啊啊啊啊啊啊啊啊啊啊啊啊", "А-а-а!")), ["А-а-а!"])

    def test_a_long_varied_line_still_needs_russian_words(self):
        with self.assertRaisesRegex(InvalidAnswer, "связный русский текст"):
            check(("他一个人走在回家的路上想着很多事情", "Он..."))


def labels(path: Path, name: str, xpath: str) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        root = etree.fromstring(archive.read(name))
    return ["".join(node.itertext()).strip() for node in root.xpath(xpath)]


class ContentsTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.directory = Path(self.temporary.name).resolve()

    def tearDown(self):
        self.temporary.cleanup()

    def translate(self, chapters, order=lambda units: units):
        source = self.directory / "book.epub"
        write_epub(source, chapters)
        book = read_book(source)
        units = [unit for section in book.sections for unit in section]
        for number, unit in order(list(enumerate(units))):
            unit.replace(f"Вариант {number}")
        output = self.directory / "out.epub"
        book.write(output)
        return output

    def test_a_contents_entry_takes_the_translation_of_its_heading(self):
        for order in (lambda units: units, lambda units: units[::-1]):
            with self.subTest(reverse=order([1, 2]) == [2, 1]):
                output = self.translate([("c0.xhtml", xhtml("<h2>第1章 标题</h2><p>他走了很久。</p>")),
                                         ("c1.xhtml", xhtml("<h2>第2章 标题</h2><p>她笑了。</p>"))], order)
                headings = labels(output, "OEBPS/c0.xhtml", "//*[local-name()='h2']")
                headings += labels(output, "OEBPS/c1.xhtml", "//*[local-name()='h2']")
                self.assertEqual(labels(output, "OEBPS/nav.xhtml", "//*[local-name()='nav'][1]//*[local-name()='a']"), headings)

    def test_a_heading_found_twice_leaves_the_entry_its_own_translation(self):
        output = self.translate([("c0.xhtml", xhtml("<h2>第1章 标题</h2><p>他走了。</p><p>第1章 标题</p>")),
                                 ("c1.xhtml", xhtml("<h2>第2章 标题</h2><p>她笑了。</p>"))])
        entries = labels(output, "OEBPS/nav.xhtml", "//*[local-name()='nav'][1]//*[local-name()='a']")
        self.assertNotIn(entries[0], labels(output, "OEBPS/c0.xhtml", "//*[local-name()='h2' or local-name()='p']"))
        self.assertEqual(entries[1], labels(output, "OEBPS/c1.xhtml", "//*[local-name()='h2']")[0])
