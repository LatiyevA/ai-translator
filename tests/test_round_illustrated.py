"""The pictures of a DOCX, an ODT and a Kindle book stand at their places in the translation in another format."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import struct
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_round_kindle import kindle
from test_round_own_cover import W
from test_round_pictures import COVER, LAKE, MAP, png

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.drawn import own_pictures, placed
from ai_translator.ebook import Novel, Picture, Section
from ai_translator.provider import Usage
from ai_translator.uniting import read_novel
from ai_translator.word import write_docx

RUSSIAN = {"第一章 湖": "Глава 1. Озеро", "他来到湖边。": "Он вышел к озеру.", "水面很平静。": "Вода была спокойна.", "第二章 路": "Глава 2. Дорога", "他打开地图。": "Он развернул карту."}


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"entries": []} if "entries" in schema["properties"] else {
            "translations": [{"id": block["id"], "text": RUSSIAN[block["text"]]} for block in json.loads(data)["blocks"]]}


class IllustratedTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def translated(self, path, suffix=".epub"):
        target, output = path.with_name(f"перевод{suffix}"), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(path), "-o", str(target), "--force"]) or 0, 0, output.getvalue())
        book = read_novel(target, datetime(2026, 1, 1, tzinfo=timezone.utc))
        return book.cover, [(section.title, [text.image.data if isinstance(text, Picture) else text for text in section.paragraphs]) for section in book.sections if section.title or section.paragraphs]

    CHAPTERS = [("Глава 1. Озеро", ["Он вышел к озеру.", LAKE.data, "Вода была спокойна."]), ("Глава 2. Дорога", [MAP.data, "Он развернул карту."])]

    def word(self, *body):
        path, names = self.folder / "湖.docx", {"cover": COVER.data, "lake": LAKE.data, "map": MAP.data, "dot": png(8, 8, 4)}
        drawing = '<w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:Choice><w:drawing><a:blip r:embed="{0}"/></w:drawing></mc:Choice>' \
            '<mc:Fallback><w:pict><v:imagedata xmlns:v="urn:schemas-microsoft-com:vml" r:id="{0}"/></w:pict></mc:Fallback></mc:AlternateContent></w:r>'
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", f"<w:document {W}><w:body>" + "".join(
                "<w:p>" + "".join(drawing.format(part) if part in names else f"<w:r><w:t>{part}</w:t></w:r>" for part in line.split("|")) + "</w:p>" for line in body) + "</w:body></w:document>")
            archive.writestr("word/_rels/document.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
                f'<Relationship Id="{name}" Type="image" Target="media/{name}.png"/>' for name in names) + "</Relationships>")
            for name, data in names.items():
                archive.writestr(f"word/media/{name}.png", data)
        return path

    def test_word(self):
        # The picture inside a paragraph stands after it, and the dot of a list is no picture.
        path = self.word("cover", "第一章 湖", "他来到|lake|湖边。", "dot|水面很平静。", "第二章 路", "map", "他打开地图。")
        for suffix in (".epub", ".docx", ".fb2"):
            with self.subTest(suffix):
                cover, chapters = self.translated(path, suffix)
                self.assertEqual(cover, COVER)
                self.assertEqual(chapters, self.CHAPTERS)

    def test_a_folder_and_an_archive_of_documents(self):
        # The second chapter opens with a picture, and its heading is only in the name of the file.
        chapters = self.folder / "книга"
        chapters.mkdir()
        self.word("第一章 湖", "他来到|lake|湖边。", "水面很平静。").rename(chapters / "1.docx")
        self.word("map", "他打开地图。").rename(chapters / "第二章 路.docx")
        (chapters / "封面.jpg").write_bytes(COVER.data)
        with zipfile.ZipFile(self.folder / "архив.zip", "w") as archive:
            for path in chapters.iterdir():
                archive.write(path, f"книга/{path.name}")
        for source in (chapters, self.folder / "архив.zip"):
            with self.subTest(source.name):
                cover, translated = self.translated(source)
                self.assertEqual(cover, COVER)
                self.assertEqual(translated, self.CHAPTERS)

    def test_the_cover_beside_a_txt(self):
        path = self.folder / "湖.txt"
        path.write_text("第一章 湖\n他来到湖边。\n", encoding="utf-8")
        self.assertIsNone(self.translated(path)[0])
        path.with_suffix(".jpg").write_text("not a picture", encoding="utf-8")
        self.assertIsNone(self.translated(path)[0])
        path.with_suffix(".png").write_bytes(COVER.data)
        self.assertEqual(self.translated(path)[0], COVER)

    def test_a_document_of_ours_keeps_its_title_page(self):
        moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for author in ("Линь Му", ""):
            book = Novel("Озеро", author, [Section("Глава 1. Озеро", 1, ["Вода блестела.", Picture("", LAKE), "Лодка плыла."])], moment, COVER)
            write_docx(book, self.folder / "x.docx")
            again = read_novel(self.folder / "x.docx", moment)
            self.assertEqual((again.title, again.author, again.cover, again.sections), (book.title, author, COVER, book.sections))
        # What Word writes in the properties by itself is no title.
        path = self.word("他来到湖边。")
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("docProps/core.xml", '<c xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Microsoft Word</dc:title><dc:creator>Admin</dc:creator></c>')
        self.assertEqual((read_novel(path, moment).title, read_novel(path, moment).author), ("湖", ""))

    def test_open_document(self):
        path = self.folder / "湖.odt"
        names = 'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:xlink="http://www.w3.org/1999/xlink"'
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("content.xml", f'<text:text {names}><text:p><draw:frame><draw:image xlink:href="Pictures/c.png"/></draw:frame></text:p><text:p>第一章 湖</text:p><text:p>他来到湖边。</text:p><text:p><draw:frame><draw:image xlink:href="Pictures/a.png"/></draw:frame></text:p>'
                             '<text:p>水面很平静。</text:p><text:p>第二章 路</text:p><text:p><draw:frame><draw:image xlink:href="Pictures/b.png"/></draw:frame></text:p><text:p>他打开地图。</text:p></text:text>')
            archive.writestr("Pictures/a.png", LAKE.data)
            archive.writestr("Pictures/b.png", MAP.data)
            archive.writestr("Pictures/c.png", COVER.data)
        self.assertEqual(self.translated(path), (COVER, self.CHAPTERS))

    def test_kindle(self):
        for version, first, second in ((6, '<img recindex="00002">', '<img recindex="00003">'),
                                       (8, '<img src="kindle:embed:0002?mime=image/png"/>', '<svg><image xlink:href="kindle:embed:0003?mime=image/png"/></svg>')):
            text = f'<img recindex="00001"/><h2>第一章 湖</h2><p>他来到湖边。</p><p>{first}</p><p>水面很平静。</p><mbp:pagebreak/><h2>第二章 路</h2><div>{second}</div><p>他打开地图。</p>'
            whole = bytearray(kindle(text=text, version=version, title="湖", cover=COVER.data))
            # Two more records of pictures after the cover.
            amount, = struct.unpack_from(">H", whole, 76)
            starts = [struct.unpack_from(">L", whole, 78 + 8 * number)[0] for number in range(amount)]
            records = [bytes(whole[a:b]) for a, b in zip(starts, [*starts[1:], len(whole)])] + [LAKE.data, MAP.data]
            place, table = 78 + 8 * len(records) + 2, b""
            for number, record in enumerate(records):
                table += struct.pack(">LL", place, number)
                place += len(record)
            path = self.folder / "湖.mobi"
            path.write_bytes(bytes(whole[:76]) + struct.pack(">H", len(records)) + table + bytes(2) + b"".join(records))
            with self.subTest(version):
                cover, chapters = self.translated(path)
                self.assertEqual(cover, COVER)
                self.assertEqual(chapters, self.CHAPTERS)

    def test_the_place_is_told_by_the_text(self):
        lines = [(0, "第一章 湖"), (2, "他来到湖边。"), (3, "水面很平静。"), (5, "第二章 上山路"), (6, "他来到湖边。")]
        # Word writes «第二章» itself, a site line is left out, and the same line stands twice.
        self.assertEqual(placed([((), COVER), (("湖", "他来到湖边"), LAKE), (("水面很平静", "上山路", "请收藏本站"), MAP), (("路", "他来到湖边"), LAKE)], lines),
                         {-1: [COVER], 2: [LAKE], 5: [MAP], 6: [LAKE]})
        self.assertEqual(placed([(("没有这一行",), LAKE)], lines), {-1: [LAKE]})
        self.assertEqual(placed([], lines), {})

    def test_a_txt_says_what_it_lacks(self):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(self.word("cover", "第一章 湖", "他来到湖边。", "lake")), "--force"]) or 0, 0, output.getvalue())
        self.assertIn("Картинок в «湖.docx»: 2.", output.getvalue())

    def test_a_damaged_document_has_none(self):
        path = self.folder / "a.docx"
        path.write_bytes(b"PK\x03\x04 no archive")
        self.assertEqual(own_pictures(path), [])
        self.assertEqual(own_pictures(self.folder / "a.txt"), [])
