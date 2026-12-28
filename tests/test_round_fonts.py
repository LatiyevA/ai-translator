import struct
import zipfile
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from test_fixes_formats import write_epub, xhtml

from ai_translator.fonts import spaced_cyrillic
from ai_translator.formats import read_book
from ai_translator.styles import _horizontal_css


def font(width, *, letter=0x0430, kind=4, square=1000):
    """The four tables that say how wide the glyph 1 of the letter is."""
    if kind == 4:
        body = struct.pack(">HHHHHHH", 4, 32, 0, 4, 4, 1, 0) + struct.pack(">HH", letter, 0xFFFF) + b"\0\0"
        body += struct.pack(">HH", letter, 0xFFFF) + struct.pack(">HH", (1 - letter) & 0xFFFF, 1) + b"\0\0\0\0"
    else:
        body = struct.pack(">HHLLL", 12, 0, 28, 0, 1) + struct.pack(">LLL", letter - 1, letter + 5, 0)
    tables = {b"cmap": struct.pack(">HHHHL", 0, 1, 3, 1 if kind == 4 else 10, 12) + body,
              b"head": bytes(18) + struct.pack(">H", square) + bytes(34), b"hhea": bytes(34) + struct.pack(">H", 2),
              b"hmtx": struct.pack(">HhHh", 500, 0, width, 0)}
    head, data = b"\0\1\0\0" + struct.pack(">HHHH", len(tables), 0, 0, 0), b""
    for tag, table in tables.items():
        head += struct.pack(">4sLLL", tag, 0, 12 + 16 * len(tables) + len(data), len(table))
        data += table
    return head + data


def packed(sfnt):
    amount = struct.unpack_from(">H", sfnt, 4)[0]
    head, data = b"wOFF" + bytes(8) + struct.pack(">H", amount) + bytes(30), b""
    for index in range(amount):
        tag, _, start, size = struct.unpack_from(">4sLLL", sfnt, 12 + 16 * index)
        table = sfnt[start:start + size]
        small = min(zlib.compress(table), table, key=len)
        head += struct.pack(">4sLLLL", tag, 44 + 20 * amount + len(data), len(small), size, 0)
        data += small
    return head + data


class FontTests(TestCase):
    def test_the_width_of_a_russian_letter(self):
        for kind in (4, 12):
            for width, spaced in ((1000, True), (520, False)):
                with self.subTest(kind=kind, width=width):
                    self.assertIs(spaced_cyrillic(font(width, kind=kind)), spaced)
                    self.assertIs(spaced_cyrillic(packed(font(width, kind=kind))), spaced)
        self.assertFalse(spaced_cyrillic(font(1000, letter=0x4E00)))

    def test_a_broken_font_is_a_usual_one(self):
        whole = font(1000)
        for length in range(0, len(whole), 3):
            spaced_cyrillic(whole[:length])
            spaced_cyrillic(packed(whole)[:length])
        for data in (b"", b"wOF2" + bytes(60), b"OTTO", bytes(100), b"PK\3\4"):
            self.assertFalse(spaced_cyrillic(data))

    def test_an_epub_leaves_the_fonts_that_space_russian_letters_out(self):
        with TemporaryDirectory() as folder:
            source, output = Path(folder) / "book.epub", Path(folder) / "out.epub"
            css = ('@font-face{font-family:"fzss";src:local("fzss"),url(fonts/a.ttf)} @font-face{font-family:good;src:url("fonts/b.ttf")}'
                   '@font-face{font-family:"kt";src:local("STKaiti"),url(res:///system/kt.ttf)} @font-face{font-family:lost;src:url(../../../x.ttf)}'
                   'p{font-family:"fzss","kt",good} h1{font:bold 2em fzss} i{font-family:lost} b{font-family:good}')
            write_epub(source, [("c0.xhtml", xhtml('<p style="font-family:KT">他走了。</p>'))],
                       manifest='<item id="css" href="style.css" media-type="text/css"/>', files=[("OEBPS/style.css", css.encode()), ("OEBPS/fonts/a.ttf", font(1000)), ("OEBPS/fonts/b.ttf", font(500))])
            read_book(source).write(output)
            with zipfile.ZipFile(output) as archive:
                written = next(archive.read(name).decode() for name in archive.namelist() if name.endswith(".css"))
                page = next(archive.read(name).decode() for name in archive.namelist() if name.endswith("c0.xhtml"))
            self.assertIn("p{font-family:good} h1{font:bold 2em serif} i{font-family:lost} b{font-family:good}", written)
            self.assertIn('@font-face{font-family:"fzss"', written)
            self.assertIn("font-family:serif", page)

    def test_words_are_not_cut_anywhere(self):
        self.assertEqual(_horizontal_css("p{word-break:break-all;color:red} td{ -ms-word-break : Break-All }"),
                         "p{word-break: normal;color:red} td{ -ms-word-break : normal }")
        self.assertEqual(_horizontal_css("p{line-break:anywhere}"), "p{line-break: normal}")
        for kept in ("p{word-wrap:break-word}", "p{word-break:keep-all}", "p{line-break:strict}"):
            self.assertEqual(_horizontal_css(kept), kept)
