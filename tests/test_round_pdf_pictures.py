"""The pictures of a PDF stand at their places in the translation, whatever way they are packed."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import struct
import zlib
from unittest import TestCase

import test_round_illustrated as illustrated
from test_round_pdf import pdf

from ai_translator.drawn import own_pictures
from ai_translator.ebook import picture_size
from ai_translator.pdf import pdf_pictures

RED, SIDE = b"\xff\x00\x10", 96
JPEG = b"\xff\xd8\xff\xc0\x00\x11\x08" + struct.pack(">HH", 80, 90) + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9"
PAGES = [[(50, 530, "第一章 湖"), (50, 510, "他来到湖边。"), (50, 300, "水面很平静。")], [(50, 530, "第二章 路"), (50, 200, "他打开地图。")]]


def image(entries: str, data: bytes) -> bytes:
    return f"<< /Type /XObject /Subtype /Image {entries} /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"


def rows(entries: str, data: bytes, bits: int = 8) -> bytes:
    return image(f"/Width {SIDE} /Height {SIDE} /BitsPerComponent {bits} /Filter /FlateDecode {entries}", zlib.compress(data))


def drawn(pictures: dict[int, bytes], places: list[list[str]], more: bytes = b"") -> bytes:
    """The book of two pages with pictures: their objects, and what every page draws."""
    book = pdf(PAGES).replace(b"/Resources <<", f"/Resources << /XObject << {' '.join(f'/I{number} {number} 0 R' for number in pictures)} >>".encode())
    for number, drawing in enumerate(places):
        start = book.index(f"{10 + 2 * number} 0 obj".encode())
        end = book.index(b"\nendstream", start)
        book = book[:end] + "".join(f"\nq {line} Q" for line in drawing).encode() + book[end:]
    objects = b"".join(f"{number} 0 obj\n".encode() + data + b"\nendobj\n" for number, data in pictures.items())
    return book.replace(b"trailer", objects + more + b"trailer")


class PdfPictureTests(TestCase):
    CHAPTERS = illustrated.IllustratedTests.CHAPTERS
    setUp, translated = illustrated.IllustratedTests.setUp, illustrated.IllustratedTests.translated

    def test_every_way_of_packing(self) -> None:
        plain = RED * SIDE * SIDE
        filtered = b"".join(b"\1" + RED + bytes(3 * (SIDE - 1)) for _ in range(SIDE))
        for name, packed, more in (
            ("a photo", image("/Width 90 /Height 80 /ColorSpace /DeviceRGB /Filter /DCTDecode", JPEG), b""),
            ("a photo packed twice", image("/Width 90 /Height 80 /ColorSpace /DeviceRGB /Filter [/FlateDecode /DCTDecode]", zlib.compress(JPEG)), b""),
            ("colors", rows("/ColorSpace /DeviceRGB", plain), b""),
            ("rows of a PNG", rows(f"/ColorSpace /DeviceRGB /DecodeParms << /Predictor 15 /Colors 3 /Columns {SIDE} >>", filtered), b""),
            ("a profile", rows("/ColorSpace [/ICCBased 70 0 R]", plain), b"70 0 obj\n<< /N 3 /Length 1 >>\nstream\nx\nendstream\nendobj\n"),
            ("gray", rows("/ColorSpace /DeviceGray", bytes(SIDE * SIDE)), b""),
            ("black and white", rows("/ColorSpace /DeviceGray", bytes((SIDE + 7) // 8 * SIDE), 1), b""),
            ("a palette", rows("/ColorSpace [/Indexed /DeviceRGB 1 <ff0010000000>]", bytes(SIDE * SIDE)), b""),
        ):
            with self.subTest(name):
                path = self.folder / "湖.pdf"
                path.write_bytes(drawn({60: packed}, [["100 0 0 100 50 350 cm /I60 Do"], ["100 0 0 100 50 350 cm /I60 Do"]], more))
                chapters = self.translated(path)[1]
                [lake] = [text for text in chapters[0][1] if isinstance(text, bytes)]
                self.assertEqual([("Глава 1. Озеро", ["Он вышел к озеру.", lake, "Вода была спокойна."]), ("Глава 2. Дорога", [lake, "Он развернул карту."])], chapters)
                path.with_suffix(".txt").unlink()
                [[_, picture], _] = own_pictures(path)
                self.assertEqual((90, 80) if "photo" in name else (SIDE, SIDE), picture_size(picture))

    def test_what_is_no_picture_of_the_book(self) -> None:
        path, plain = self.folder / "湖.pdf", RED * SIDE * SIDE
        for entries, data in (("/ColorSpace /DeviceCMYK", plain), ("/ImageMask true", plain), ("/ColorSpace /DeviceRGB", plain[:99]), ("/ColorSpace /DeviceRGB /Width 0", plain),
                              ("/ColorSpace [/Indexed /DeviceCMYK 1 <00>]", plain), ("/ColorSpace [/Indexed]", plain), ("/ColorSpace /Pattern", b"")):
            with self.subTest(entries):
                path.write_bytes(drawn({60: rows(entries, data)}, [["100 0 0 100 50 350 cm /I60 Do"], []]))
                self.assertEqual([], own_pictures(path))

    def test_a_sign_on_every_page_and_a_scan_under_the_words(self) -> None:
        from test_round_pdf import BOOK, typeset

        from ai_translator.pdf import pdf_lines
        path = self.folder / "x.pdf"
        text = typeset(BOOK * 2)
        book = pdf(text).replace(b"/Resources <<", b"/Resources << /XObject << /S 60 0 R /P 61 0 R >>")
        for number in range(len(text)):
            end = book.index(b"\nendstream", book.index(f"{10 + 2 * number} 0 obj".encode()))
            book = book[:end] + b"\nq 50 0 0 50 0 0 cm /S Do Q" + (b"\nq 300 0 0 595 0 0 cm /P Do Q" if number == 0 else b"") + book[end:]
        packed = rows("/ColorSpace /DeviceRGB", RED * SIDE * SIDE)
        path.write_bytes(book.replace(b"trailer", b"60 0 obj\n" + packed + b"\nendobj\n61 0 obj\n" + packed + b"\nendobj\ntrailer"))
        self.assertGreater(len(text), 2)
        self.assertEqual(BOOK * 2, pdf_lines(path))
        self.assertEqual([], [picture for _, picture in pdf_pictures(path) if picture])
