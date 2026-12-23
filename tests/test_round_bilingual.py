"""Round 160: a bilingual book shows the Chinese paragraph under each translated one."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lxml import etree

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.ebook import write_epub
from ai_translator.formats import read_book
from ai_translator.provider import Usage

SOURCE = "《雪夜》\r\n作者：林某\r\n第一章 雪\r\n　　他走了。\r\n\r\n　　她来了。"
TEXTS = {"《雪夜》": "«Снежная ночь»", "作者：林某": "Автор: Линь Моу", "第一章 雪": "Глава 1. Снег", "他走了。": "Он ушёл.",
         "她来了。": "Она пришла."}
FB2 = """<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink"><description>
<title-info><genre>sf</genre><author><nickname>x</nickname></author><book-title>x</book-title><lang>zh</lang></title-info>
</description><body><section><title><p>第一章 雪</p></title><p id="a">他<strong>走</strong>了。</p>
<p>她来了。<image l:href="#i"/></p></section></body></FictionBook>"""


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        def text(source):
            parts = pipeline.ANCHOR.split(source)
            marks = pipeline.ANCHOR.findall(source)
            return TEXTS["".join(parts)] + "".join(mark + "!" for mark in marks)
        return {"translations": [{"id": block["id"], "text": text(block["text"])} for block in json.loads(data)["blocks"]]}


class BilingualTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def run_cli(self, book, *arguments):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(book), "--no-auto-glossary", *arguments]) or 0, 0, output.getvalue())
        return output.getvalue()

    def test_a_txt_and_the_books_made_from_it(self):
        book = self.folder / "book.txt"
        book.write_bytes(SOURCE.encode())
        self.run_cli(book)
        single = (self.folder / "book.ru.txt").read_bytes()
        self.assertIn("Запросов к модели: 0.", self.run_cli(book, "--bilingual"))
        self.assertEqual((self.folder / "book.zh-ru.txt").read_bytes().decode(),
                         "«Снежная ночь»\r\n《雪夜》\r\nАвтор: Линь Моу\r\n作者：林某\r\nГлава 1. Снег\r\n　　Он ушёл.\r\n　　他走了。\r\n\r\n"
                         "　　Она пришла.\n　　她来了。")
        self.assertEqual((self.folder / "book.ru.txt").read_bytes(), single)
        for suffix in (".epub", ".fb2"):
            target = self.folder / f"b.zh-ru{suffix}"
            self.run_cli(book, "--bilingual", "-o", str(target))
            if suffix == ".epub":
                with zipfile.ZipFile(target) as archive:
                    page = etree.fromstring(archive.read("OEBPS/part00001.xhtml"))
                    self.assertIn("<dc:title>Снежная ночь</dc:title>", archive.read("OEBPS/content.opf").decode())
                lines = [(line.text, line.get("lang")) for line in page.iterfind(".//{*}body/{*}p")]
            else:
                xml_lang = "{http://www.w3.org/XML/1998/namespace}lang"
                lines = [(line.text, line.get(xml_lang)) for line in etree.parse(target).iterfind("{*}body/{*}section/{*}p")]
            self.assertEqual(lines, [("Он ушёл.", None), ("他走了。", "zh"), ("Она пришла.", None), ("她来了。", "zh")])

    def test_an_fb2_keeps_its_titles_and_pictures_single(self):
        book = self.folder / "book.fb2"
        book.write_text(FB2, encoding="utf-8")
        self.run_cli(book, "--bilingual")
        section = etree.parse(self.folder / "book.zh-ru.fb2").find("{*}body/{*}section")
        self.assertEqual(["".join(line.itertext()) for line in section.iterfind("{*}p")],
                         ["Он ушёл.!!", "他走了。", "Она пришла.!", "她来了。"])
        self.assertEqual((len(section.findall("{*}title/{*}p")), len(section.findall(".//{*}image"))), (1, 1))
        self.assertEqual([line.get("id") for line in section.iterfind("{*}p")], ["a", None, None, None])

    def test_an_epub_shows_the_original_below(self):
        source = self.folder / "book.txt"
        source.write_text("第一章 雪\n他走了。\n她来了。\n", encoding="utf-8")
        book = self.folder / "book.epub"
        write_epub(read_book(source).arrange("雪夜"), book)
        with patch.dict(TEXTS, {"雪夜": "Снежная ночь"}):
            self.run_cli(book, "--bilingual")
            self.run_cli(book, "--bilingual", "--force", "--fix", "Она пришла", "--fix-text", "Она вошла.")
        with zipfile.ZipFile(self.folder / "book.zh-ru.epub") as archive:
            page = etree.fromstring(archive.read("OEBPS/part00001.xhtml"))
        self.assertEqual([(line.text, line.get("lang")) for line in page.iterfind(".//{*}p")],
                         [("Он ушёл.", None), ("他走了。", "zh"), ("Она вошла.", None), ("她来了。", "zh")])
        self.assertEqual(len(page.findall(".//{*}h2")), 1)

    def test_a_footnote_does_not_hide_the_original_but_a_line_of_links_does(self):
        book = self.folder / "book.fb2"
        book.write_text(FB2.replace('<p id="a">他<strong>走</strong>了。</p>', '<p>他走了。<a l:href="#n" type="note">[1]</a></p>'
                                    '<p><a l:href="#n">她来了。</a></p>'), encoding="utf-8")
        parsed = read_book(book)
        for section in parsed.sections:
            for unit in section:
                if unit.show_original is not None:
                    unit.show_original()
        parsed.write(self.folder / "out.fb2")
        section = etree.parse(self.folder / "out.fb2").find("{*}body/{*}section")
        self.assertEqual(["".join(line.itertext()) for line in section.iterfind("{*}p")],
                         ["他走了。[1]", "他走了。", "她来了。", "她来了。", "她来了。"])
