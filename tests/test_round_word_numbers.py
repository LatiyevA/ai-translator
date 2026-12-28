"""The numbers that Word puts before headings by itself reach the text."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree

from ai_translator.webpage import every_line
from ai_translator.word_numbers import _KINDS, Numbers, chinese

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def level(place, kind, text, extra=""):
    return f'<w:lvl w:ilvl="{place}"><w:start w:val="1"/><w:numFmt w:val="{kind}"/>{extra}<w:lvlText w:val="{text}"/></w:lvl>'


def paragraph(text, style="", number=None):
    look = f'<w:pStyle w:val="{style}"/>' if style else ""
    if number:
        look += f'<w:numPr><w:ilvl w:val="{number[1]}"/><w:numId w:val="{number[0]}"/></w:numPr>'
    return f"<w:p><w:pPr>{look}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"


NUMBERING = (f'<w:numbering {W}><w:abstractNum w:abstractNumId="0">' + level(0, "chineseCountingThousand", "第%1章", '<w:pStyle w:val="H1"/>') + level(1, "decimal", "%1.%2")
             + level(2, "decimalEnclosedCircle", "%3", '<w:suff w:val="nothing"/>') + '</w:abstractNum><w:abstractNum w:abstractNumId="1">' + level(0, "bullet", "•")
             + '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
             '<w:num w:numId="3"><w:abstractNumId w:val="0"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="10"/></w:lvlOverride></w:num></w:numbering>')
STYLES = (f'<w:styles {W}><w:style w:type="paragraph" w:default="1" w:styleId="N"/><w:style w:type="paragraph" w:styleId="H1"><w:basedOn w:val="N"/>'
          '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style><w:style w:type="paragraph" w:styleId="H1a"><w:basedOn w:val="H1"/></w:style></w:styles>')


class WordNumbersTests(TestCase):
    def test_a_document(self):
        body = "".join((paragraph("雪夜", "H1"), paragraph("他走了。"), paragraph("小节", number=(1, 1)), paragraph("小节二", number=(1, 1)), paragraph("点", number=(1, 2)),
                        paragraph("", "H1"), paragraph("归来", "H1a"), paragraph("小节", number=(1, 1)), paragraph("项目", number=(2, 0)),
                        paragraph("无号", "H1", (0, 0)), paragraph("终章", number=(3, 0)), paragraph("错", number=(99, 7))))
        with TemporaryDirectory() as folder:
            path = Path(folder, "a.docx")
            with zipfile.ZipFile(path, "w") as archive:
                for name, text in (("document", f"<w:document {W}><w:body>{body}</w:body></w:document>"), ("numbering", NUMBERING), ("styles", STYLES)):
                    archive.writestr(f"word/{name}.xml", text)
            # LibreOffice prints the same.
            self.assertEqual(every_line(path), ["第一章 雪夜", "他走了。", "一.1 小节", "一.2 小节二", "①点", "", "第三章 归来", "三.1 小节", "项目", "无号", "第十章 终章", "错"])

    def test_kinds(self):
        for number, text in ((1, "一"), (10, "十"), (12, "十二"), (20, "二十"), (105, "一百零五"), (110, "一百一十"), (1000, "一千"), (1010, "一千零一十"), (12345, "12345")):
            self.assertEqual(chinese(number), text)
        self.assertEqual([_KINDS[kind](14) for kind in ("upperRoman", "lowerLetter", "decimalZero", "ideographDigital", "none")], ["XIV", "n", "14", "一四", ""])
        self.assertEqual(_KINDS["upperLetter"](28), "BB")

    def test_a_damaged_document(self):
        loop = etree.fromstring(f'<w:styles {W}><w:style w:styleId="A"><w:basedOn w:val="B"/></w:style><w:style w:styleId="B"><w:basedOn w:val="A"/></w:style></w:styles>')
        line = etree.fromstring(f"<w:body {W}>{paragraph('一', 'A')}</w:body>")[0]
        self.assertEqual((Numbers(None, loop).of(line), Numbers(None, None).of(line), Numbers(loop, None).of(line)), ("", "", ""))
