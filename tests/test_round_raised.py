import tempfile
import unittest
import zipfile
from pathlib import Path

from ai_translator.markup import raised_note
from ai_translator.pdf import _page_lines, _Piece, _without_footnotes
from ai_translator.webpage import every_line, story_lines

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_ODT = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"')


class RaisedTests(unittest.TestCase):
    """The numbers of notes and the readings of characters are no part of the story."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_note_or_measure(self) -> None:
        for before, text in (("她推开门", "1"), ("雪停了。", "[12]"), ("雪停了。", "注3"), ("закрыла дверь", "2"), ("дверь.", "*")):
            self.assertTrue(raised_note(before, text), before + text)
        for before, text in (("x", "2"), ("三十米", "2"), ("20 м", "2"), ("20 км", "2"), ("他说", "是"), ("", "1"), ("第1", "2")):
            self.assertFalse(raised_note(before, text), before + text)

    def test_page(self) -> None:
        page = self.folder / "a.html"
        page.write_text("<html><body><h1>第一章 初雪</h1><p>她推开门<sup><a href='#n1'>[1]</a></sup>，外面下着大雪。</p>"
                        "<p><ruby>林<rp>(</rp><rt>lín</rt><rp>)</rp></ruby>雪走了，屋子有三十米<sup>2</sup>。</p></body></html>", encoding="utf-8")
        for read in (every_line, story_lines):
            self.assertEqual(["第一章 初雪", "她推开门，外面下着大雪。", "林雪走了，屋子有三十米2。"], [line for line in read(page) if line])

    def test_word(self) -> None:
        def run(text: str, raised: bool = False) -> str:
            return f"<w:r>{'<w:rPr><w:vertAlign w:val=%ssuperscript%s/></w:rPr>' % (chr(34), chr(34)) if raised else ''}<w:t>{text}</w:t></w:r>"

        path = self.folder / "a.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", f"<w:document {_W}><w:body><w:p>{run('她推开门')}{run('1', True)}{run('，走了。')}</w:p>"
                                                  f"<w:p>{run('公式是x')}{run('2', True)}</w:p></w:body></w:document>")
        self.assertEqual(["她推开门，走了。", "公式是x2"], every_line(path))

    def test_odt(self) -> None:
        path = self.folder / "a.odt"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("content.xml", f"<office:document-content {_ODT}><office:automatic-styles><style:style style:name='T1' style:family='text'>"
                             "<style:text-properties style:text-position='super 58%'/></style:style><style:style style:name='T2' style:family='text'/></office:automatic-styles>"
                             "<office:body><office:text><text:p>她推开门<text:span text:style-name='T1'>1</text:span>，走了<text:span text:style-name='T2'>2</text:span>步。</text:p>"
                             "</office:text></office:body></office:document-content>")
        self.assertEqual(["她推开门，走了2步。"], every_line(path))

    def test_rtf(self) -> None:
        def hans(text: str) -> bytes:
            return b"".join(b"\\u%d?" % ord(character) for character in text)

        path = self.folder / "a.rtf"
        path.write_bytes(b"{\\rtf1\\ansi " + hans("她推开门") + b"{\\super 1}" + hans("，走了。") + b"\\super 2\\nosupersub\\par x\\super 2\\nosupersub  y"
                         + b"\\par " + hans("他") + b"{\\super{\\b 3}}" + hans("说") + b"\\par}")
        self.assertEqual(["她推开门，走了。", "x2 y", "他说"], every_line(path))

    def test_pdf_line_out_of_order(self) -> None:
        lines = _page_lines([_Piece(72, 500, 12, "他说：", 108), _Piece(108, 500, 12, "“", 113), _Piece(149, 500, 12, "”", 154),
                             _Piece(113, 500, 12, "走吧。", 149), _Piece(154, 504, 7, "1", 157), _Piece(157, 500, 12, "x", 163), _Piece(163, 504, 7, "2", 167)])
        self.assertEqual(["他说：“走吧。”x2"], [line.text for line in lines])

    def test_pdf_cells_and_footnotes(self) -> None:
        lines = _page_lines([_Piece(72, 500, 12, "甲", 84), _Piece(275, 500, 12, "乙", 287), _Piece(72, 90, 7, "1", 75), _Piece(77, 86, 12, "木门。", 113)])
        self.assertEqual([("甲 乙", False), ("1木门。", True)], [(line.text, line.note == "1") for line in lines])

    def test_pdf_footnote_is_left_out(self) -> None:
        page = _page_lines([_Piece(72, 500, 12, "她推开门", 120), _Piece(120, 504, 7, "1", 123), _Piece(123, 500, 12, "，外面下着", 183),
                            _Piece(72, 100, 7, "1", 75), _Piece(77, 96, 10, "木门。", 107), _Piece(72, 84, 10, "很旧。", 102)])
        self.assertEqual(["她推开门，外面下着"], [line.text for line in _without_footnotes(page)])
        # A verse with its number is the text itself.
        verses = _page_lines([_Piece(72, 504, 7, "1", 75), _Piece(77, 500, 12, "起初。", 113), _Piece(72, 484, 7, "2", 75), _Piece(77, 480, 12, "后来。", 113)])
        self.assertEqual(2, len(_without_footnotes(verses)))


if __name__ == "__main__":
    unittest.main()
