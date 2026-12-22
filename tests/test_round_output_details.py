"""Written books: FB2 without lang, contents entries styled differently from the heading, form feeds in TXT."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import re
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree

import test_fixes_formats as books
from ai_translator.formats import read_book
from ai_translator.pipeline import _translations, batches

HAN_RUN = re.compile(r"[\u3400-\u9fff]+")
FB2 = ('<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
       '<description><title-info><genre>prose</genre><author><nickname>某</nickname></author>'
       '<book-title>书名</book-title>{lang}<sequence name="x"/></title-info></description>'
       '<body><section><p>他来了。</p></section></body></FictionBook>')


class Folder(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def write_translated(self, path: Path, output: Path, table: dict | None = None) -> None:
        book = read_book(path, with_chapters=True)
        for section in book.sections:
            for unit in section:
                unit.replace((table or {}).get(unit.source) or HAN_RUN.sub("Рус", unit.source))
        book.write(output)


class Fb2LanguageTests(Folder):
    def test_a_translated_fb2_without_lang_gets_one_in_schema_order(self):
        path = self.directory / "book.fb2"
        path.write_text(FB2.format(lang=""), encoding="utf-8")
        output = self.directory / "out.fb2"
        self.write_translated(path, output)
        root = etree.parse(str(output)).getroot()
        title, original = root[0][0], root[0][1]
        self.assertEqual([etree.QName(child).localname for child in title],
                         ["genre", "author", "book-title", "lang", "src-lang", "sequence"])
        self.assertEqual((title[3].text, title[4].text), ("ru", "zh"))
        self.assertEqual(etree.QName(original).localname, "src-title-info")
        self.assertEqual(original.find("{*}lang").text, "zh")

    def test_an_existing_lang_is_still_used(self):
        path = self.directory / "book.fb2"
        path.write_text(FB2.format(lang="<lang>zh</lang>"), encoding="utf-8")
        output = self.directory / "out.fb2"
        self.write_translated(path, output)
        title = etree.parse(str(output)).getroot()[0][0]
        self.assertEqual([child.text for child in title.iterfind("{*}lang")], ["ru"])


class ContentsStylingTests(Folder):
    def test_an_entry_styled_differently_from_its_heading_keeps_its_own_markup(self):
        nav = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
               'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head><body><nav epub:type="toc">'
               '<ol><li><a href="c0.xhtml#h"><span class="num">第一章</span> 风云</a></li></ol></nav></body></html>')
        path = self.directory / "book.epub"
        books.write_epub(path, [("c0.xhtml", books.xhtml('<h1 id="h">第一章 <em>风云</em></h1><p>正文。</p>'))],
                         nav_in_spine=False)
        with zipfile.ZipFile(path) as archive:
            entries = [(info, archive.read(info)) for info in archive.infolist()]
        with zipfile.ZipFile(path, "w") as archive:
            for info, data in entries:
                archive.writestr(info, nav.encode() if info.filename == "OEBPS/nav.xhtml" else data)
        output = self.directory / "out.epub"
        self.write_translated(path, output, {"第一章 ⟦A1⟧风云⟦A2⟧": "Глава первая. ⟦A1⟧Буря⟦A2⟧",
                                             "⟦A1⟧第一章⟦A2⟧ 风云": "⟦A1⟧Глава 1⟦A2⟧ Ветер"})
        with zipfile.ZipFile(output) as archive:
            page = archive.read("OEBPS/nav.xhtml").decode()
        self.assertIn('<span class="num">Глава 1</span> Ветер', page)


class FormFeedTests(Folder):
    def test_an_answer_that_keeps_the_form_feed_of_its_line_is_accepted(self):
        path = self.directory / "book.txt"
        path.write_text("他走了很远。\x0c她来了。\n", encoding="utf-8")
        group = next(iter(batches(read_book(path), 2000)))
        self.assertEqual(_translations({"translations": [{"id": 1, "text": "Он ушёл далеко.\x0cОна пришла."}]}, group),
                         ["Он ушёл далеко.\x0cОна пришла."])
        path.write_text("他走了很远。她来了。\n", encoding="utf-8")
        group = next(iter(batches(read_book(path), 2000)))
        with self.assertRaisesRegex(Exception, "корректный текст"):
            _translations({"translations": [{"id": 1, "text": "Он ушёл далеко.\x0cОна пришла."}]}, group)

    def test_the_kept_form_feed_reaches_the_written_book(self):
        path, output = self.directory / "book.txt", self.directory / "book.ru.txt"
        path.write_text("他走了很远。\x0c她来了。\r\n第二行。\r\n", encoding="utf-8")
        self.write_translated(path, output, {"他走了很远。\x0c她来了。": "Он ушёл далеко.\x0cОна пришла.",
                                             "第二行。": "Вторая\u2028строка."})
        self.assertEqual(output.read_bytes().decode("utf-8"),
                         "Он ушёл далеко.\x0cОна пришла.\r\nВторая\u2028строка.\r\n")
