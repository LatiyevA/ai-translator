"""A model that keeps losing the marks of the markup does not stop the book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage
from test_fixes_formats import write_epub, xhtml

TEXTS = {"床前明月光": "У постели лунный свет. Будто иней на земле. Подниму глаза на месяц. Опущу и вспомню дом.", "他走了很久": "Он шёл долго.", "她": "Она пришла.",
         "见注": "Смотри примечание."}


class Backend:
    calls = 0
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        Backend.calls += 1
        return {"translations": [{"id": block["id"], "text": next((text for original, text in TEXTS.items() if original in block["text"]), "Глава")}
                                 for block in json.loads(data)["blocks"]]}


class LostMarkTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.epub"

    def translate(self, body, *arguments):
        write_epub(self.book, [("c0.xhtml", xhtml(f"<h1>第1章 标题</h1>{body}"))])
        output = io.StringIO()
        Backend.calls = 0
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            status = cli(["translate", "--no-auto-glossary", "--force", *arguments, str(self.book)]) or 0
        return status, output.getvalue()

    def page(self):
        with zipfile.ZipFile(self.folder / "book.ru.epub") as archive:
            return archive.read("OEBPS/c0.xhtml").decode()

    def test_the_marks_are_put_back(self):
        body = '<p><span class="t">他走了很久。</span></p><p>床前明月光，<br/>疑是地上霜。<br/>举头望明月，<br/>低头思故乡。</p><p>她来了。</p>'
        status, output = self.translate(body)
        self.assertEqual(status, 0, output)
        self.assertIn('<p><span class="t">Он шёл долго.</span></p>', self.page())
        self.assertIn("<p>У постели лунный свет.<br/>Будто иней на земле.<br/>Подниму глаза на месяц.<br/>Опущу и вспомню дом.</p>", self.page())
        # The mended answer is the one that is kept.
        page = self.page()
        self.assertEqual((self.translate(body)[0], Backend.calls, self.page()), (0, 0, page))

    def test_a_link_must_keep_its_words(self):
        status, output = self.translate('<p>见注<a href="#n">一</a>，他说。</p>')
        self.assertEqual(status, 1)
        self.assertIn("Нарушены метки разметки", output)
