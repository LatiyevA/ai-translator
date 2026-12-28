"""Round 461: RTF and ODT become a TXT like the documents of Word."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import random
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.formats import unsupported_format
from ai_translator.rich_text import rtf_lines
from ai_translator.webpage import every_line


def bytes_of(text, encoding="gb18030"):
    return "".join(f"\\'{byte:02x}" for byte in text.encode(encoding))


RTF = ("{\\rtf1\\ansi\\ansicpg936\\deff0{\\fonttbl{\\f0\\fnil\\fcharset134 " + bytes_of("宋体") + ";}{\\f1\\fcharset136 Ming;}{\\f2\\fcharset204 Times;}}"
       "{\\colortbl;\\red0\\green0\\blue0;}{\\stylesheet{\\s0 Normal;}}{\\info{\\title " + bytes_of("书") + "}}{\\header " + bytes_of("雪夜") + "\\par}\r\n"
       "\\pard\\f0\\fs24 " + bytes_of("第一章 雪") + "\\par\r\n{\\b " + bytes_of("他") + "}" + bytes_of("来了") + "\\'a1\\'a3\\line " + bytes_of("天黑了。") + "\\par\\par "
       "{\\f1 " + bytes_of("門開了", "cp950") + "}\\u12290?{\\v " + bytes_of("隐藏") + "}\\par {\\uc2\\u-28585\\'c0\\'cf\\u20102\\'c1\\'cb}{\\*\\unknown abc}{\\f2 " + bytes_of("Снег", "cp1251")
       + "} \\{a\\}\\emdash b\\~c\\par \\u-10176?\\u-8448? {\\pict\\pngblip 89504e47}{\\field{\\*\\fldinst HYPERLINK x}{\\fldrslt link}}\\par}")


class RichTextTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli([*map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def odt(self, body):
        path = self.folder / "雪夜.odt"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("content.xml", '<o:document-content xmlns:o="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:t="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
                             f"<o:body><o:text>{body}</o:text></o:body></o:document-content>")
        return path

    def test_what_rtf_says(self):
        path = self.folder / "雪夜.rtf"
        path.write_bytes(RTF.encode("ascii"))
        self.assertEqual(rtf_lines(path), ["第一章 雪", "他来了。", "天黑了。", "", "門開了。", "遗了Снег {a}—b c", "𠌀 link"])
        self.assertIn("Текст взят из файла «雪夜.rtf»", self.run_cli("join", path))
        self.assertIn("第一章 雪\n他来了。\n天黑了。", (self.folder / "雪夜.txt").read_text(encoding="utf-8"))

    def test_what_odt_says(self):
        path = self.odt('<t:tracked-changes><t:p>删</t:p></t:tracked-changes>\n<t:h t:outline-level="1">第一章<t:s/>雪</t:h>\n<t:p>他<t:span>来<t:span>了</t:span></t:span>。<t:line-break/>天黑了。'
                        "<t:note><t:note-citation>1</t:note-citation><t:note-body><t:p>注</t:p></t:note-body></t:note></t:p><t:p/>\n<t:list><t:list-item><t:p>信</t:p></t:list-item></t:list>")
        self.assertEqual(every_line(path), ["第一章 雪", "他来了。", "天黑了。", "（注：注）", "", "信"])
        self.assertIn("Текст взят из файла «雪夜.odt»", self.run_cli("join", path))

    def test_what_cannot_be_read_is_said(self):
        for name, data in (("a.rtf", b"text"), ("a.odt", b"PK"), ("b.odt", b"")):
            (self.folder / name).write_bytes(data)
            self.assertRegex(self.run_cli("join", self.folder / name, code=1), "не похож на документ|повреждён|пуст")
        self.assertIn("Документ RTF превратит", unsupported_format(Path("a.rtf")))

    def test_damaged_files_do_not_break_the_reader(self):
        choice, path = random.Random(5), self.folder / "a.rtf"
        for _ in range(300):
            data = bytearray(RTF.encode("ascii"))
            for _ in range(5):
                data[choice.randrange(6, len(data))] = choice.randrange(256)
            path.write_bytes(data)
            rtf_lines(path)
