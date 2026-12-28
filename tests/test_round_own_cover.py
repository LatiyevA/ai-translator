"""The cover of a Kindle book and of a DOCX goes to the translation in another format."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_round_kindle import kindle
from test_round_pictures import COVER, LAKE

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage
from ai_translator.uniting import read_novel
from ai_translator.webpage import own_cover

W = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
     'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
PICTURE, TEXT = '<w:p><w:r><w:drawing><a:blip r:embed="r7"/></w:drawing></w:r></w:p>', "<w:p><w:r><w:t>他走了。</w:t></w:r></w:p>"


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"entries": []} if "entries" in schema["properties"] else {
            "translations": [{"id": block["id"], "text": "Он ушёл."} for block in json.loads(data)["blocks"]]}


class OwnCoverTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def translated(self, path, *arguments):
        target, output = path.with_suffix(".epub"), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(path), "-o", str(target), "--force", *map(str, arguments)]) or 0, 0, output.getvalue())
        return read_novel(target, datetime(2026, 1, 1, tzinfo=timezone.utc)).cover

    def word(self, body, target="media/image1.png"):
        path = self.folder / "a.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
            archive.writestr("word/_rels/document.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                             f'<Relationship Id="r7" Type="image" Target="{target}"/></Relationships>')
            archive.writestr("word/media/image1.png", COVER.data)
        return path

    def test_kindle(self):
        path = self.folder / "雪夜.mobi"
        path.write_bytes(kindle(title="雪夜", cover=COVER.data))
        self.assertEqual(self.translated(path), COVER)
        (self.folder / "lake.png").write_bytes(LAKE.data)
        self.assertEqual(self.translated(path, "--cover", self.folder / "lake.png"), LAKE)
        for options in ({}, {"title": "雪夜"}, {"title": "雪夜", "cover": b"GIF89a"}):
            path.write_bytes(kindle(**options))
            self.assertIsNone(self.translated(path))
        path.write_bytes(b"x" * 90)
        self.assertIsNone(own_cover(path))

    def test_word(self):
        self.assertEqual(self.translated(self.word(PICTURE + TEXT)), COVER)
        self.assertEqual(own_cover(self.word(PICTURE + TEXT, "/word/media/image1.png")), COVER.data)
        for body, target in ((TEXT + PICTURE, "media/image1.png"), (PICTURE + TEXT, "media/no.png"), (TEXT, "")):
            self.assertIsNone(own_cover(self.word(body, target)))
        (self.folder / "b.docx").write_bytes(b"no")
        self.assertIsNone(own_cover(self.folder / "b.docx"))
