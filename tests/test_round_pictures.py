"""Round 440: the illustrations of a book go with it into another format."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import re
import struct
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator import ebook
from ai_translator.checking import read_paragraphs
from ai_translator.ebook import Cover, Novel, Picture, Section
from ai_translator.formats import read_book
from ai_translator.rearrange import novel_from_epub, novel_from_fb2, only_translated

MOMENT = datetime(2026, 1, 2, tzinfo=timezone.utc)


def png(width: int, height: int, colour: int = 0) -> bytes:
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    rows = b"".join(b"\0" + bytes([colour]) * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


COVER, LAKE, MAP = (Cover(png(120, 160, colour), "image/png") for colour in (1, 2, 3))


def lines(novel):
    return [(section.title, [(str(line), line.image) if isinstance(line, Picture) else line for line in section.paragraphs]) for section in novel.sections]


class PictureTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def novel(self, words=("Глава 1. Озеро", "Вода блестела.", "Лодка плыла.", "Глава 2. Дорога", "Он достал карту.")):
        first, water, boat, second, road = words
        return Novel("Озеро", "Линь Му", [Section(first, 1, [water, Picture("Озеро «Тихое»", LAKE), boat]),
                                          Section(second, 1, [Picture("", MAP), road, Picture("Озеро ещё раз", LAKE)])], MOMENT, COVER)

    def write(self, name, novel=None):
        path = self.folder / name
        ebook.writer(path, lambda _: novel or self.novel())(path)
        return path

    def test_there_and_back(self):
        for name, read in (("a.epub", lambda path: novel_from_epub(path, "", MOMENT)), ("a.fb2", lambda path: novel_from_fb2(path.read_bytes(), "", MOMENT))):
            found = read(self.write(name))
            self.assertEqual(lines(found), [("Глава 1. Озеро", ["Вода блестела.", ("Озеро «Тихое»", LAKE), "Лодка плыла."]),
                                            ("Глава 2. Дорога", [("Иллюстрация", MAP), "Он достал карту.", ("Озеро ещё раз", LAKE)])], name)
            self.assertEqual(found.cover, COVER)
            self.assertEqual([item.text for item in read_paragraphs(self.folder / name)],
                             ["Глава 1. Озеро", "Вода блестела.", "Лодка плыла.", "Глава 2. Дорога", "Он достал карту."])

    def test_every_format_has_them_once(self):
        with zipfile.ZipFile(self.write("a.docx")) as archive:
            self.assertEqual(sorted(name for name in archive.namelist() if "media" in name), ["word/media/cover.png", "word/media/picture1.png", "word/media/picture2.png"])
            self.assertEqual(archive.read("word/media/picture2.png"), MAP.data)
            document, links = (archive.read(name).decode() for name in ("word/document.xml", "word/_rels/document.xml.rels"))
        self.assertEqual(re.findall(r'r:embed="(\w+)"', document), ["cover", "picture1", "picture2", "picture1"])
        self.assertEqual(len(set(re.findall(r'<wp:docPr id="(\d+)"', document))), 4)
        self.assertIn('descr="Озеро «Тихое»"', document)
        # 120 pixels of 96 to an inch.
        self.assertEqual(document.count('cx="1143000" cy="1524000"'), 6)
        self.assertEqual(links.count("/image"), 3)
        page = self.write("a.html").read_text(encoding="utf-8")
        self.assertEqual((page.count("<img"), page.count("data:image/png")), (4, 4))
        with zipfile.ZipFile(self.write("a.epub")) as archive:
            self.assertEqual(sum(name.endswith(".png") for name in archive.namelist()), 3)
        for name in ("a.txt", "a.zip"):
            data = self.write(name).read_bytes()
            self.assertNotIn("Иллюстрация".encode(), data)
        self.assertEqual((self.folder / "a.txt").read_text(encoding="utf-8").split("\n")[2:8],
                         ["", "Глава 1. Озеро", "", "Вода блестела.", "Лодка плыла.", ""])

    def test_ornaments_stay_behind(self):
        line, icon = Cover(png(300, 100, 9), "image/png"), Cover(png(20, 20), "image/png")
        paragraphs = [part for number in range(4) for part in (f"Абзац {number}.", Picture("", line))]
        novel = Novel("Озеро", "", [Section("Глава 1", 1, [*paragraphs, Picture("", icon), Picture("", MAP)])], MOMENT)
        found = novel_from_epub(self.write("a.epub", novel), "", MOMENT)
        self.assertEqual(lines(found), [("Глава 1", ["Абзац 0.", "Абзац 1.", "Абзац 2.", "Абзац 3.", ("Иллюстрация", MAP)])])

    def test_the_book_of_a_run(self):
        source = self.write("книга.epub", self.novel(("第一章 湖", "湖水发亮。", "小船漂过。", "第二章 路", "他拿出地图。")))
        book = read_book(source)
        texts = {"第一章 湖": "Глава 1. Озеро", "湖水发亮。": "Вода блестела.", "小船漂过。": "Лодка плыла.", "第二章 路": "Глава 2. Дорога", "他拿出地图。": "Он достал карту."}
        for section in book.sections:
            for unit in section:
                unit.replace(texts.get(unit.source, unit.source))
        target = self.folder / "книга.fb2"
        book.writer(target, source)(target)
        self.assertEqual([image for _, part in lines(novel_from_fb2(target.read_bytes(), "", MOMENT)) for image in part if isinstance(image, tuple)],
                         [("Озеро «Тихое»", LAKE), ("Иллюстрация", MAP), ("Озеро ещё раз", LAKE)])

    def test_a_part_of_a_book_has_only_its_own_pictures(self):
        novel = self.novel(("Глава 1. Озеро", "Вода блестела.", "Лодка плыла.", "第二章 路", "他拿出地图。"))
        self.assertEqual([title for title, _ in lines(only_translated(novel))], ["Глава 1. Озеро"])

    def test_a_broken_picture_is_left_out(self):
        path = self.write("a.fb2")
        data = re.sub(rb"(<binary id=\"picture1.png\"[^>]*>)[^<]*", rb"\1###", path.read_bytes())
        self.assertEqual([image for _, part in lines(novel_from_fb2(data, "", MOMENT)) for image in part if isinstance(image, tuple)], [("Иллюстрация", MAP)])
