"""Round 143: a translated TXT saved as an EPUB or an FB2 with a title, chapters and a table of contents."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lxml import etree

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.ebook import _credits, novel, write_epub
from ai_translator.formats import read_book
from ai_translator.txt_structure import _txt_headings
from ai_translator.provider import Usage

TEXTS = {
    "《雪夜》": "«Снежная ночь»", "作者：林某": "Автор: Линь Моу", "第一卷 风起": "Том 1. Ветер", "卷首的话。": "Слово к тому.",
    "第一章 雪": "Глава 1. Снег & лёд", "他走了。": "Он ушёл.", "她笑了。": "Она <улыбнулась>.", "第二章 雨": "Глава 2. Дождь",
    "天亮了。": "Рассвело.", "第二卷 山": "Том 2. Гора", "第三章 归": "Глава 3. Возвращение", "他们回家了。": "Они вернулись домой.",
}
SOURCE = """《雪夜》
作者：林某

第一卷 风起
卷首的话。
第一章 雪
　　他走了。
　　她笑了。

　　***
第二章 雨
　　天亮了。
第二卷 山
第三章 归
　　他们回家了。
"""
MOMENT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
XHTML = "{http://www.w3.org/1999/xhtml}"


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        blocks = json.loads(data)["blocks"]
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in blocks]}


class EbookTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "книга.txt"
        self.book.write_text(SOURCE, encoding="utf-8")
        os.utime(self.book, (MOMENT.timestamp(), MOMENT.timestamp()))

    def run_cli(self, *arguments):
        errors = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend()), \
                redirect_stdout(io.StringIO()), redirect_stderr(errors):
            code = cli(["translate", str(self.book), "--no-auto-glossary", *arguments]) or 0
        return code, errors.getvalue()

    def test_an_epub_has_the_title_the_chapters_and_both_tables_of_contents(self):
        target = self.folder / "снег.epub"
        code, errors = self.run_cli("-o", str(target))
        self.assertEqual(code, 0, errors)
        with zipfile.ZipFile(target) as archive:
            first = archive.infolist()[0]
            self.assertEqual((first.filename, first.compress_type), ("mimetype", zipfile.ZIP_STORED))
            package = etree.fromstring(archive.read("OEBPS/content.opf"))
            nav = etree.fromstring(archive.read("OEBPS/nav.xhtml"))
            ncx = etree.fromstring(archive.read("OEBPS/toc.ncx"))
            names = set(archive.namelist())
            text = "".join(archive.read(name).decode() for name in sorted(names) if "/part" in name)
        dublin = "{http://purl.org/dc/elements/1.1/}"
        self.assertEqual([package.findtext(f".//{dublin}{name}") for name in ("title", "creator", "language")],
                         ["Снежная ночь", "Линь Моу", "ru"])
        self.assertEqual(package.findtext(".//{*}meta"), "2026-01-02T03:04:05Z")
        self.assertTrue(all(f"OEBPS/{item.get('href')}" in names for item in package.iter("{*}item")))
        titles = ["Том 1. Ветер", "Глава 1. Снег & лёд", "Глава 2. Дождь", "Том 2. Гора", "Глава 3. Возвращение"]
        self.assertEqual([link.text for link in nav.iter(XHTML + "a")], titles)
        self.assertEqual([label.text for label in ncx.findall(".//{*}navMap//{*}text")], titles)
        tops = nav.findall(f".//{XHTML}nav/{XHTML}ol/{XHTML}li")
        self.assertEqual([len(top.findall(f"{XHTML}ol/{XHTML}li")) for top in tops], [2, 1])
        self.assertIn("Она &lt;улыбнулась&gt;.", text)
        # The title page has the title and the author, so they are not repeated before the first volume.
        self.assertNotIn("Линь Моу", text)
        self.assertIn('<p class="break">***</p>', text)
        book = read_book(target, with_chapters=True)
        self.assertEqual(sum(map(len, book.sections)), 0)

    def test_an_fb2_keeps_text_and_sections_apart(self):
        for name in ("снег.fb2", "снег.ru.fb2.zip"):
            with self.subTest(name=name):
                target = self.folder / name
                code, errors = self.run_cli("-o", str(target))
                self.assertEqual(code, 0, errors)
                if name.endswith(".zip"):
                    with zipfile.ZipFile(target) as archive:
                        self.assertEqual(archive.namelist(), ["снег.ru.fb2"])
                        content = archive.read("снег.ru.fb2")
                else:
                    content = target.read_bytes()
                root = etree.fromstring(content)
                self.assertEqual(root.findtext(".//{*}book-title"), "Снежная ночь")
                self.assertEqual(root.findtext(".//{*}title-info/{*}author/{*}nickname"), "Линь Моу")
                volumes = [section for section in root.findall("{*}body/{*}section") if section.find("{*}title") is not None]
                self.assertEqual([volume.findtext("{*}title/{*}p") for volume in volumes], ["Том 1. Ветер", "Том 2. Гора"])
                self.assertEqual([len(volume.findall("{*}section")) for volume in volumes], [3, 1])
                for section in root.iter("{*}section"):
                    kinds = {etree.QName(child).localname for child in section} - {"title"}
                    self.assertTrue(kinds == {"section"} or kinds and "section" not in kinds, kinds)
                read_book(target)

    def test_the_txt_stays_the_default_and_other_books_keep_their_format(self):
        self.assertEqual(self.run_cli()[0], 0)
        self.assertIn("Глава 2. Дождь\n", (self.folder / "книга.ru.txt").read_text(encoding="utf-8"))
        code, errors = self.run_cli("-o", str(self.folder / "книга.mobi"))
        self.assertEqual(code, 2)
        self.assertIn(".txt, .epub, .fb2, .fb2.zip, .docx, .html, .pdf, .zip", errors)
        self.book = self.folder / "книга.fb2"
        self.book.write_text("<FictionBook/>", encoding="utf-8")
        code, errors = self.run_cli("-o", str(self.folder / "книга.mobi"))
        self.assertIn("в одном из форматов: .fb2, .txt, .epub", errors)

    def test_the_finished_part_can_be_an_epub(self):
        self.assertEqual(self.run_cli("--force")[0], 0)
        target = self.folder / "часть.epub"
        self.assertEqual(self.run_cli("--partial", "-o", str(target))[0], 0)
        read_book(target)

    def arranged(self, *lines, anchors=None):
        source = [line and line + "\n" for line in lines]
        headings = _txt_headings(source, {}, anchors)
        return novel([(line, line) if line else None for line in lines], headings, "имя", MOMENT)

    def test_a_printed_contents_list_makes_no_chapters(self):
        chapters = [f"第{number}章 山{number}" for number in range(1, 6)]
        book = self.arranged("目录", *chapters, *(line for chapter in chapters for line in (chapter, "текст")))
        self.assertEqual([(section.title, len(section.paragraphs)) for section in book.sections],
                         [("", 6), *((chapter, 1) for chapter in chapters)])
        book = self.arranged(chapters[0], chapters[0], "текст", chapters[1], "текст")
        self.assertEqual([section.title for section in book.sections], chapters[:2])

    def test_borders_of_the_user_get_their_titles(self):
        long = "Очень длинный первый абзац, " * 10
        book = self.arranged("Пролог", long, "", "дальше", anchors={1: "雪", 2: "Начало", 3: "山"})
        self.assertEqual([section.title for section in book.sections], ["Пролог", "Начало", "дальше"])

    def test_an_empty_line_marks_a_scene_only_where_it_is_rare(self):
        book = self.arranged("а", "б", "в", "", "г", "д", "е")
        self.assertEqual(book.sections[0].paragraphs, ["а", "б", "в", "", "г", "д", "е"])
        self.assertEqual(self.arranged("а", "", "б", "", "в").sections[0].paragraphs, ["а", "б", "в"])

    def test_title_and_author_lines(self):
        for lines, expected in (
            ([("《雪夜》作者：林某", "«Снежная ночь», автор: Линь Моу")], ("Снежная ночь", "Линь Моу")),
            ([("书名：《雪夜》", "Название: «Снежная ночь»"), ("文/林某", "Текст: Линь Моу")], ("Снежная ночь", "Линь Моу")),
            ([("他读了《雪夜》这本书。", "Он читал «Снежную ночь».")], ("", "")),
            ([("雪夜", "Снежная ночь"), None], ("", "")),
            ([("雪夜", "Снежная ночь"), None, ("作者：林某", "Автор: Линь Моу")], ("Снежная ночь", "Линь Моу")),
            ([("更多小说请访问：www.x.com", "Больше книг: www.x.com"), ("作者:林某", "Автор: Линь Моу")], ("", "Линь Моу")),
            ([("书名：雪夜", "Название: Снежная ночь"), ("作者：林某 著", "Автор: Линь Моу")], ("Снежная ночь", "Линь Моу")),
            ([("【书名】：雪夜", "[Название]: Снежная ночь"), ("【作者】：林某", "[Автор]: Линь Моу")],
             ("Снежная ночь", "Линь Моу")),
            ([("《雪夜》（校对版全本）", "«Снежная ночь» (выверенная полная версия)")], ("Снежная ночь", "")),
        ):
            with self.subTest(lines=lines):
                self.assertEqual(_credits(lines)[:2], expected)

    def test_the_same_translation_gives_the_same_file(self):
        first, second = self.folder / "1.epub", self.folder / "2.epub"
        for target in (first, second):
            write_epub(self.arranged("第一章 山", "\x0cтекст"), target)
        self.assertEqual(first.read_bytes(), second.read_bytes())
