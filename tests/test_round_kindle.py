"""Round 458: a book of Kindle, MOBI or AZW3, becomes a TXT and is checked like the others."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import struct
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.checking import read_paragraphs
from ai_translator.cli import main as cli
from ai_translator.formats import unsupported_format
from ai_translator.joining import join_archive
from ai_translator.kindle import kindle_page
from ai_translator.webpage import every_line, story_lines

PAGES = ('<html><head><title>雪夜</title><guide><reference title="目录" type="toc" filepos=1 /></guide></head><body><h1>雪夜</h1><mbp:pagebreak/>'
         "<h2>第一章 雪</h2><p>他来了。他来了，他来了，他又来了。</p><p height='0'><b>天</b>黑了。</p><mbp:pagebreak/>"
         "<h2>第二章 夜</h2><p>她走了。&nbsp;</p><p>Hello  world, hello  world.</p></body></html>")
LINES = ["雪夜", "第一章 雪", "他来了。他来了，他来了，他又来了。", "天黑了。", "第二章 夜", "她走了。", "Hello world, hello world."]


def squeezed(data):
    """The compression of PalmDOC, every kind of its codes."""
    out, place = bytearray(), 0
    while place < len(data):
        best = 0
        for length in range(min(10, len(data) - place), 2, -1):
            found = data.rfind(data[place:place + length], max(0, place - 2047), place + length - 1)
            if 0 <= found < place:
                best, distance = length, place - found
                break
        if best:
            out += struct.pack(">H", 0x8000 | distance << 3 | best - 3)
            place += best
        elif data[place] == 0x20 and place + 1 < len(data) and 0x40 <= data[place + 1] < 0x80:
            out.append(data[place + 1] | 0x80)
            place += 2
        elif 9 <= data[place] < 0x80:
            out.append(data[place])
            place += 1
        else:
            out += bytes((1, data[place]))
            place += 1
    return bytes(out)


def kindle(text=PAGES, packing=2, version=6, tails=0, locked=0, styles="", encoding="utf-8", page=65001, title="", author="", cover=b""):
    data = (text + styles).encode(encoding)
    parts = [data[start:start + 100] for start in range(0, len(data), 100)]
    end = []
    for number, part in enumerate(parts):
        part = squeezed(part) if packing == 2 else part
        if tails & 1:
            # The first bytes of the character that goes on in the next record.
            part += b"ab"[:number % 3] + bytes((number % 3,))
        for kind in (1, 2):
            if tails >> kind & 1:
                body = b"x" * (kind * 100)
                size = len(body) + 2
                part += body + bytes((0x80 | size >> 7, size & 0x7F))
        end.append(part)
    head = bytearray(struct.pack(">HHLHHHH", packing, 0, len(data), len(parts), 4096, locked, 0))
    head += b"MOBI" + struct.pack(">LLLLL", 232, 2, page, 1, version) + bytes(300)
    struct.pack_into(">H", head, 242, tails)
    struct.pack_into(">LL", head, 192, len(parts) + 1 if styles else 0xFFFFFFFF, 2 if styles else 1)
    if title:
        struct.pack_into(">L", head, 128, 0x40)
        named = [struct.pack(">LL", kind, 8 + len(text)) + text for kind, text in ((100, author.encode(encoding)), (503, title.encode(encoding)), *([(201, bytes(4))] if cover else []))]
        # The record stands right after the head, which tells its own length.
        head[248:] = b"EXTH" + struct.pack(">LL", 12 + sum(map(len, named)), len(named)) + b"".join(named)
    if cover:
        struct.pack_into(">L", head, 108, len(end) + 1)
    records = [bytes(head), *end, *([cover] if cover else [])]
    if styles:
        whole = len(text.encode(encoding))
        records.append(b"FDST" + struct.pack(">LLLLLL", 12, 2, 0, whole, whole, len(data)))
    place = 78 + 8 * len(records) + 2
    table = b""
    for number, record in enumerate(records):
        table += struct.pack(">LL", place, number)
        place += len(record)
    return b"book".ljust(60, b"\0") + b"BOOKMOBI" + bytes(8) + struct.pack(">H", len(records)) + table + bytes(2) + b"".join(records)


class KindleTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def write(self, name="雪夜.mobi", **options):
        path = self.folder / name
        path.write_bytes(kindle(**options))
        return path

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli([*map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def test_every_way_the_text_is_packed(self):
        for options in ({}, {"packing": 1}, {"tails": 1}, {"tails": 7}, {"tails": 6, "packing": 1}, {"version": 8, "styles": "p{color:red}中文"},
                        {"encoding": "gb18030", "page": 936}):
            with self.subTest(options):
                path = self.write(**options)
                self.assertEqual([item.text for item in read_paragraphs(path)], LINES)
                self.assertNotIn("color", kindle_page(path))

    def test_the_title_that_no_page_has(self):
        text = "<html><body><h2>第一章 雪</h2><p>他来了。</p></body></html>"
        self.assertEqual([item.text for item in read_paragraphs(self.write(text=text, title="雪夜行", author="林某"))], ["《雪夜行》", "作者：林某", "第一章 雪", "他来了。"])
        self.assertEqual([item.text for item in read_paragraphs(self.write(title="雪夜", author="林某"))], LINES)
        book = self.write(text=text, title="雪夜行", author="林某", name="a.mobi")
        self.run_cli("join", book)
        self.assertIn("《雪夜行》\n作者：林某\n", (self.folder / "a.txt").read_text(encoding="utf-8"))

    def test_the_parts_of_a_newer_book(self):
        part = '<?xml version="1.0"?><!DOCTYPE html><html xmlns="x"><head><title>雪夜</title></head><body class="a"></body></html>'
        text = f"{part}<h2>第一章 雪</h2><p>他来了。</p>{part}<h2>第二章 夜</h2><p>她走了。</p>"
        self.assertEqual([(item.text, item.opens) for item in read_paragraphs(self.write("a.azw3", text=text, version=8, styles="css"))],
                         [("第一章 雪", 1), ("他来了。", None), ("第二章 夜", 2), ("她走了。", None)])

    def test_the_book_becomes_a_txt(self):
        self.assertIn("Текст взят из файла «雪夜.mobi»", self.run_cli("join", self.write()))
        self.assertEqual([line for line in (self.folder / "雪夜.txt").read_text(encoding="utf-8").split("\n") if line], LINES)
        self.assertIn("第二章 夜", self.run_cli("inspect", self.folder / "雪夜.txt", "--list-chapters"))

    def test_the_book_is_checked(self):
        translation = self.folder / "перевод.txt"
        translation.write_text("Снежная ночь\nГлава 1. Снег\nОн пришёл. Пришёл, пришёл, снова пришёл.\nСтемнело.\nГлава 2. Ночь\nОн ушёл.\nHello world, hello world.", encoding="utf-8")
        self.assertIn("Абзацев в оригинале 7, в переводе 7.", self.run_cli("check", self.write(), translation))

    def test_what_cannot_be_read_is_said(self):
        for options, words in (({"locked": 2}, "защищена от копирования"), ({"packing": 17480}, "программой Calibre")):
            self.assertIn(words, self.run_cli("join", self.write(**options), code=1))
        good = kindle()
        path = self.folder / "b.mobi"
        for data in (good[:200], good[:-40] + b"\x80" * 40, good[:76] + b"\xff\xff" + good[78:], good[:90], b"BOOK" * 20):
            path.write_bytes(data)
            self.assertRegex(self.run_cli("join", path, code=1), "повреждена|не похож|нет китайского")
        self.assertIn("ai-translator join", unsupported_format(Path("book.azw3")))

    def test_a_book_in_an_archive_is_named(self):
        import zipfile
        path = self.folder / "a.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("雪夜.mobi", kindle())
        with self.assertRaisesRegex(ValueError, "Распакуйте архив и выберите её"):
            join_archive(path)


class PageTests(TestCase):
    def test_a_page_saved_by_word(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        page = folder / "a.html"
        page.write_text("<html><body><h1>第一章 雪</h1><p class=MsoNormal>他来了。<o:p></o:p></p><p>她走了。</p></body></html>", encoding="utf-8")
        self.assertEqual(story_lines(page), ["第一章 雪", "他来了。", "她走了。"])
        # Tags that nobody closed.
        page.write_text("<html><body>" + "<font><div>" * 900 + "他来了。<p>她走了。</body></html>", encoding="utf-8")
        self.assertEqual([line for line in every_line(page) if line], ["他来了。", "她走了。"])
