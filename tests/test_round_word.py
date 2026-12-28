"""Round 424: a translation of a TXT as a Word document."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import struct
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lxml import etree

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.ebook import Cover
from ai_translator.provider import Usage
from ai_translator.word import picture_size

TEXTS = {"《雪夜》": "«Снежная ночь»", "作者：林某": "Автор: Линь", "第一卷 山": "Том 1. Горы", "第一章 雪": "Глава 1. Снег", "他来了。": "— Он <пришёл> & ушёл.",
         "衙门很大。": "Ямэнь был огромен.", "第二章 夜": "Глава 2. Ночь", "她走了。": "Она ушла."}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in json.loads(data)["blocks"]]}


class WordTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book, self.word = self.folder / "book.txt", self.folder / "book.docx"
        self.book.write_text("《雪夜》\n作者：林某\n\n第一卷 山\n\n第一章 雪\n\n他来了。\n衙门很大。\n\n第二章 夜\n\n她走了。\n", encoding="utf-8")

    def parts(self, *arguments):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(self.book), "--no-auto-glossary", "-o", str(self.word), "--force", *map(str, arguments)]) or 0, 0, output.getvalue())
        with zipfile.ZipFile(self.word) as archive:
            self.assertIsNone(archive.testzip())
            return {name: archive.read(name) for name in archive.namelist()}

    def lines(self, content):
        return [(line.find(f"{W}pPr/{W}pStyle").get(f"{W}val"), "".join(line.itertext()), line.find(f"{W}pPr/{W}pageBreakBefore") is not None)
                for line in etree.fromstring(content).iter(f"{W}p") if line.find(f"{W}pPr") is not None]

    def test_headings_text_and_footnotes(self):
        parts = self.parts("--footnotes")
        self.assertEqual(self.lines(parts["word/document.xml"]), [
            ("Title", "Снежная ночь", False), ("Subtitle", "Линь", False), ("Heading1", "Том 1. Горы", True), ("Heading2", "Глава 1. Снег", False),
            ("BodyText", "—\u00a0Он <пришёл> & ушёл.", False), ("BodyText", "Ямэнь был огромен.", False), ("Heading2", "Глава 2. Ночь", True),
            ("BodyText", "Она ушла.", False)])
        reference = etree.fromstring(parts["word/document.xml"]).find(f".//{W}footnoteReference").get(f"{W}id")
        note = next(note for note in etree.fromstring(parts["word/footnotes.xml"]) if note.get(f"{W}id") == reference)
        self.assertIn("управа", "".join(note.itertext()))
        self.assertIn("<dc:title>Снежная ночь</dc:title><dc:creator>Линь</dc:creator>", parts["docProps/core.xml"].decode())
        for name, content in parts.items():
            if name.endswith((".xml", ".rels")):
                etree.fromstring(content)
        # Everything that the document refers to is in the file, and has a type.
        for link in etree.fromstring(parts["word/_rels/document.xml.rels"]):
            self.assertIn(f"word/{link.get('Target')}", parts)
        for part in etree.fromstring(parts["[Content_Types].xml"]).iterfind("{*}Override"):
            self.assertIn(part.get("PartName")[1:], parts)

    def test_the_original_and_the_cover(self):
        cover = self.folder / "cover.png"
        cover.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 600, 900) + b"0" * 9)
        parts = self.parts("--bilingual", "--cover", cover)
        self.assertEqual(parts["word/media/cover.png"], cover.read_bytes())
        self.assertIn(b'r:embed="cover"', parts["word/document.xml"])
        lines = self.lines(parts["word/document.xml"])
        self.assertEqual(lines[1], ("Title", "Снежная ночь", True))
        self.assertIn(("Original", "她走了。", False), lines)
        first = self.word.read_bytes()
        self.parts("--bilingual", "--cover", cover)
        self.assertEqual(self.word.read_bytes(), first)

    def test_the_size_of_a_picture(self):
        jpeg = b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc4\x00\x03c\xff\xc2\x00\x0b\x08" + struct.pack(">HH", 900, 600) + b"0000"
        self.assertEqual(picture_size(Cover(jpeg, "image/jpeg")), (600, 900))
        for data in (jpeg[:20], jpeg[:4], b"\xff\xd8\xff", b"\xff\xd8\xff\xff\xff"):
            self.assertEqual(picture_size(Cover(data, "image/jpeg")), (2, 3))
        self.assertEqual(picture_size(Cover(b"\x89PNG\r\n\x1a\n", "image/png")), (2, 3))
