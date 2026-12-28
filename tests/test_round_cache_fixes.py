"""Fixes the user approved on December 22 although they change requests for some cached books."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import read_book


class Folder(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def rewrite(self, path: Path, name: str, change) -> None:
        with zipfile.ZipFile(path) as archive:
            entries = [(info, archive.read(info)) for info in archive.infolist()]
        with zipfile.ZipFile(path, "w") as archive:
            for info, data in entries:
                archive.writestr(info, change(data) if info.filename == name else data)


class MediaTypeTests(Folder):
    def test_a_chapter_whose_media_type_is_spelled_differently_is_translated(self):
        for spelling in ("Application/XHTML+XML", "application/xhtml+xml; charset=utf-8", " application/xhtml+xml"):
            with self.subTest(spelling=spelling):
                path = self.directory / "book.epub"
                books.write_epub(path, [("c0.xhtml", books.xhtml("<p>第一章正文。</p>"))])
                self.rewrite(path, "OEBPS/content.opf", lambda data: data.replace(
                    b'href="c0.xhtml" media-type="application/xhtml+xml"',
                    f'href="c0.xhtml" media-type="{spelling}"'.encode()))
                self.assertIn(["章", "第一章正文。"], books.sources(read_book(path)))


class InlineTargetTests(Folder):
    def test_units_are_the_same_with_and_without_chapters(self):
        bodies = {
            "anchor": '<div><p>第一章开始了。</p> <a id="c2"></a>第二章的文字。<br/>继续。</div>',
            "drawing": ('<div><p>第一章开始了。</p> <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                        '<text id="c2">第二章标题</text></svg>第二章的文字。</div>'),
        }
        for kind, body in bodies.items():
            with self.subTest(kind=kind):
                path = self.directory / f"{kind}.epub"
                books.write_epub(path, [("c0.xhtml", books.xhtml(body))])
                self.rewrite(path, "OEBPS/nav.xhtml", lambda data: data.replace(
                    b'<li><a href="c0.xhtml">', b'<li><a href="c0.xhtml#c1">', 1).replace(
                    b"</ol></nav>", '<li><a href="c0.xhtml#c2">第二章</a></li></ol></nav>'.encode(), 1))
                plain = books.sources(read_book(path))
                chapters = read_book(path, with_chapters=True)
                self.assertEqual(books.sources(chapters), plain)
                self.assertGreaterEqual(len(chapters.chapters), 2)


class LongParagraphTests(TestCase):
    def test_a_paragraph_without_sentence_ends_is_cut_at_a_comma_and_keeps_numbers_whole(self):
        from ai_translator.pipeline import _split

        clause = "那一年里走过了很多地方，"
        text = clause * 199 + "他共计12345人在那一年里走过了很多地方，" * 30
        parts = list(_split(text, 2400))
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(part.endswith("，") for part in parts[:-1]))
        self.assertTrue(all("12345" in part or "123" not in part for part in parts))

    def test_a_number_at_a_bare_cut_stays_whole(self):
        from ai_translator.pipeline import _split

        text = "门" * 2397 + "12345" + "门" * 100
        parts = list(_split(text, 2400))
        self.assertEqual("".join(parts), text)
        self.assertTrue(any(part.startswith("12345") for part in parts) or any(part.endswith("12345") for part in parts))


class StricterNumberTests(TestCase):
    def test_rough_amounts_with_a_base_and_a_unit(self):
        from ai_translator.numerals import numeric_verdict

        for source, target in (("一百二三十", "120–130"), ("一千五六", "1500–1600"), ("三四十万", "300 000–400 000"),
                               ("两三千万", "20 000 000–30 000 000")):
            with self.subTest(source=source):
                self.assertTrue(numeric_verdict(source, target))
        # A single joined number is no longer taken for the amount; proofreading gets it.
        self.assertIsNone(numeric_verdict("一百二三十", "330"))
        self.assertIsNone(numeric_verdict("一千五六", "1056"))

    def test_variant_characters_and_a_full_hour(self):
        from ai_translator.numerals import numeric_verdict

        self.assertTrue(numeric_verdict("二○二○年", "2020"))
        self.assertFalse(numeric_verdict("二○二○年", "2030"))
        self.assertTrue(numeric_verdict("淩晨三點", "03:00"))
        self.assertTrue(numeric_verdict("叄", "3"))
        self.assertTrue(numeric_verdict("十二点整。", "12:00."))
        self.assertFalse(numeric_verdict("十二点整", "13:00"))

    def test_spoken_shorthand_has_only_its_spoken_value(self):
        from ai_translator.numerals import numeric_contradiction

        self.assertTrue(numeric_contradiction("一百二", "102 юаня"))
        self.assertFalse(numeric_contradiction("一百二", "120 юаней"))
        self.assertTrue(numeric_contradiction("两万五", "20 005 юаней"))
        self.assertFalse(numeric_contradiction("一百零二", "102 юаня"))


class TxtHeadingTests(Folder):
    def chapters(self, text: str) -> list[str]:
        from ai_translator.formats import read_chapters

        path = self.directory / "book.txt"
        path.write_text(text, encoding="utf-8")
        return [chapter.title for chapter in read_chapters(path, None)]

    def test_latin_and_cyrillic_headings_open_chapters(self):
        self.assertEqual(self.chapters("Chapter 1\n\n他来了。\n\nChapter 2\n\n她走了。\n"), ["Chapter 1", "Chapter 2"])
        self.assertEqual(self.chapters("Глава 1\n他来了。\nГлава 2\n她走了。\n"), ["Глава 1", "Глава 2"])

    def test_headings_without_a_space_and_with_qidian_prefixes(self):
        self.assertEqual(self.chapters("第一章风起云涌\n他来了。\n第二章我来了\n她走了。\n第三章你是谁？\n他笑了。\n"),
                         ["第一章风起云涌", "第二章我来了", "第三章你是谁？"])
        self.assertEqual(self.chapters("正文卷 第一章 少年\n他来了。\nVIP卷 第二章 青年\n她走了。\n\u200b第三章 老年\n天黑了。\n"),
                         ["正文卷 第一章 少年", "VIP卷 第二章 青年", "第三章 老年"])

    def test_sentences_that_mention_a_chapter_are_not_headings(self):
        from ai_translator.txt_structure import txt_auto_title

        for line in ("第二节，是体育课。", "第一回，两人打成平手，谁也没有占到便宜。", "第一章、第二章都写完了，第三章还没动笔。",
                     "第二章里他才明白", "第三章讲的是他。"):
            with self.subTest(line=line):
                self.assertIsNone(txt_auto_title(line))
        self.assertEqual(txt_auto_title("第一章，风起"), "第一章，风起")

    def test_a_repeated_heading_or_a_volume_line_opens_one_chapter(self):
        self.assertEqual(self.chapters("第一章 风起\n第一章 风起\n他来了。\n第二章 云涌\n第二章 云涌\n她走了。\n"),
                         ["第一章 风起", "第二章 云涌"])
        self.assertEqual(self.chapters("第一卷 少年\n第一章 风起\n他来了。\n第二章 云涌\n她走了。\n"),
                         ["第一卷 少年 · 第一章 风起", "第二章 云涌"])

    def test_a_wrapped_sentence_starting_with_a_chapter_number_stays_in_its_paragraph(self):
        width = "他翻开那本古书，发现上面记载着许多奇怪的东西，其中最神秘的就是"
        lines = ["第一章 古书", width + "那", "第三章，里面记载着一种失传已久的功法。", "第二章 修炼", "他开始修炼。"]
        filler = "他走了很远很远的路，终于来到了一座高山脚下，抬头望去看不到顶。"
        text = "\n".join(lines[:1] + [filler] * 6 + lines[1:]) + "\n"
        self.assertEqual(self.chapters(text), ["第一章 古书", "第二章 修炼"])
