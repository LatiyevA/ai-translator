"""Round 430: a translated EPUB or FB2 in another format, with its chapters, notes and cover."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import base64
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.markup import HAN
from ai_translator.provider import Usage
from ai_translator.rearrange import novel_from_epub, novel_from_fb2

TEXTS = {"雪夜": "Снежная ночь", "林某": "Линь", "第一章 雪": "Глава 1. Снег", "第二章 夜": "Глава 2. Ночь", "第三章 山": "Глава 3. Горы", "他来了": "Он пришёл", "他来了。": "Он пришёл.", "天黑了。": "Стемнело.",
         "她走了。": "Она ушла.", "衙门很大。": "Ямэнь был огромен.", "官府。": "Управа.", "目录": "Содержание"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
PAGE = '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>雪夜</title></head><body>{}</body></html>'
PAGES = {
    "title.xhtml": "<h1>雪夜</h1><p>林某</p>",
    # The heading is a usual paragraph, and only the contents tell that it is one. A <br/> parts the lines.
    "one.xhtml": '<div><p class="t">第一章 雪</p>他来了。<br/>天黑了。<p>衙门很大。<a href="notes.xhtml#n1"><sup>[1]</sup></a></p><hr/><p><i>她走了。</i></p></div>',
    "two.xhtml": '<h2 id="two">第二章 夜</h2><ul><li>她走了。</li></ul><h2 id="three">第三章 山</h2><blockquote><p>天黑了。</p></blockquote><table><tr><td>他来了。</td><td>她走了。</td></tr></table>',
    "notes.xhtml": '<p id="n1"><a href="one.xhtml#r1">[1]</a> 官府。</p>',
}
FB2 = f"""<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink"><description><title-info><genre>sf</genre>
<author><first-name>林某</first-name></author><book-title>雪夜</book-title><coverpage><image l:href="#c.png"/></coverpage><lang>zh</lang></title-info></description>
<body><title><p>雪夜</p></title><section><title><p>第一章 雪</p></title><p>他来了。</p><empty-line/><p>衙门很大。<a l:href="#n1" type="note">[1]</a></p></section>
<section><title><p>第二章 夜</p></title><poem><stanza><v>天黑了。</v></stanza></poem></section></body>
<body name="notes"><section id="n1"><title><p>1</p></title><p>官府。</p></section></body><binary id="c.png" content-type="image/png">{base64.b64encode(PNG).decode()}</binary></FictionBook>"""


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        def said(text):
            for source, translation in sorted(TEXTS.items(), key=lambda pair: -len(pair[0])):
                text = text.replace(source, translation)
            return text
        return {"translations": [{"id": block["id"], "text": said(block["text"])} for block in json.loads(data)["blocks"]]}


class OtherFormatTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.epub, self.fb2 = self.folder / "book.epub", self.folder / "book.fb2"
        self.fb2.write_bytes(FB2.encode())
        items = "".join(f'<item id="{name[:-6]}" href="{name}" media-type="application/xhtml+xml"/>' for name in PAGES)
        spine = "".join(f'<itemref idref="{name[:-6]}"/>' for name in PAGES)
        points = "".join(f'<navPoint id="{place}" playOrder="{place}"><navLabel><text>{label}</text></navLabel><content src="{target}"/></navPoint>' for place, (label, target) in enumerate(
            (("第一章 雪", "one.xhtml"), ("第二章 夜", "two.xhtml#two"), ("第三章 山", "two.xhtml#three")), 1))
        with zipfile.ZipFile(self.epub, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
            archive.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="b/c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
            archive.writestr("b/c.opf", f'<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>雪夜</dc:title><dc:creator>林某</dc:creator>'
                             f'<dc:language>zh</dc:language><meta name="cover" content="pic"/></metadata><manifest>{items}<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
                             f'<item id="pic" href="c.png" media-type="image/png"/></manifest><spine toc="ncx">{spine}</spine></package>')
            archive.writestr("b/toc.ncx", f'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><docTitle><text>雪夜</text></docTitle><navMap>{points}</navMap></ncx>')
            archive.writestr("b/c.png", PNG)
            for name, body in PAGES.items():
                archive.writestr(f"b/{name}", PAGE.format(body))

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", "--no-auto-glossary", "--force", *map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def text(self, source, *arguments):
        target = self.folder / "result.txt"
        self.run_cli(source, "-o", target, *arguments)
        return target.read_text(encoding="utf-8").replace("\u00a0", " ")

    def test_an_epub_as_a_text(self):
        self.assertEqual(self.text(self.epub), "Снежная ночь\nЛинь\n\nГлава 1. Снег\n\nОн пришёл.\nСтемнело.\nЯмэнь был огромен.\n* Управа.\n\nОна ушла.\n"
                         "\nГлава 2. Ночь\n\nОна ушла.\n\nГлава 3. Горы\n\nСтемнело.\nОн пришёл. | Она ушла.\n")

    def test_an_fb2_as_a_text(self):
        self.assertEqual(self.text(self.fb2), "Снежная ночь\nЛинь\n\nГлава 1. Снег\n\nОн пришёл.\n\nЯмэнь был огромен.\n* Управа.\n\nГлава 2. Ночь\n\nСтемнело.\n")

    def test_one_into_the_other_keeps_everything(self):
        now = datetime(2026, 1, 2, tzinfo=timezone.utc)
        self.run_cli(self.epub, "-o", self.folder / "made.fb2", "--footnotes")
        self.run_cli(self.fb2, "-o", self.folder / "made.epub")
        for novel in (novel_from_fb2((self.folder / "made.fb2").read_bytes(), "", now), novel_from_epub(self.folder / "made.epub", "", now)):
            self.assertEqual((novel.title, novel.author, novel.cover.data), ("Снежная ночь", "Линь", PNG))
            self.assertEqual([section.title for section in novel.sections][:2], ["Глава 1. Снег", "Глава 2. Ночь"])
            self.assertIn("Управа.", novel.notes.values())

    def test_the_original_a_part_and_another_name(self):
        text = self.text(self.fb2, "--bilingual")
        self.assertIn("Он пришёл.\n他来了。\n", text)
        text = self.text(self.epub, "--from-chapter", 3, "--until-chapter", 3)
        self.assertTrue(text.startswith("Снежная ночь, глава 2\nЛинь\n\nГлава 2. Ночь\n\nОна ушла.\n"), text)
        self.assertIsNone(HAN.search(text), text)
        page = self.folder / "result.html"
        self.run_cli(self.epub, "-o", page, "--title", "Метель")
        self.assertIn("<h1>Метель</h1>", page.read_text(encoding="utf-8"))
        self.assertIn("другого формата", self.run_cli(self.epub, "--title", "Метель", code=2))

    def test_the_format_of_the_book_stays_the_default(self):
        self.run_cli(self.epub)
        self.assertTrue((self.folder / "book.ru.epub").is_file())
        self.run_cli(self.epub, "-o", self.folder / "result.docx")
        with zipfile.ZipFile(self.folder / "result.docx") as archive:
            self.assertEqual(archive.read("word/media/cover.png"), PNG)
            self.assertIn("Глава 3. Горы", archive.read("word/document.xml").decode())
