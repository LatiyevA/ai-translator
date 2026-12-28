"""Round 36: an NCX with a DOCTYPE accepts &nbsp;, cache names may start with ai-translator-, and Big5 reads cp950."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lxml import etree

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.formats import _xml
from ai_translator.txt_reading import read_txt_document
from ai_translator.provider import Usage
from ai_translator.publication import validate_job_paths

NCX = (b'<?xml version="1.0"?><!DOCTYPE ncx PUBLIC "-//NISO//DTD ncx 2005-1//EN" '
       b'"http://www.daisy.org/z3986/2005/ncx-2005-1.dtd"><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/">'
       b'<docTitle><text>\xe4\xb9\xa6&nbsp;&mdash;%s</text></docTitle></ncx>')


class Backend:
    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": "Он ушёл."} for block in json.loads(data)["blocks"]]}


class EntityTests(TestCase):
    def test_named_entities_under_an_external_doctype_are_read(self):
        tree = _xml(NCX % b"", name="toc.ncx")
        self.assertEqual(tree.getroot()[0][0].text, "书\u00a0\u2014")

    def test_an_unknown_entity_is_still_refused(self):
        with self.assertRaisesRegex(ValueError, "сущности"):
            _xml(NCX % b"&custom;", name="toc.ncx")

    def test_the_entities_keep_their_text_in_xhtml(self):
        page = (b'<?xml version="1.0"?><!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "x.dtd">'
                b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>a&nbsp;b</p></body></html>')
        self.assertIn("a\u00a0b", etree.tostring(_xml(page, name="c.xhtml"), encoding="unicode"))


class NameTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def run_command(self, book, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(["translate", "--no-auto-glossary", *arguments, str(book)])
        return status, stdout.getvalue() + stderr.getvalue()

    def test_a_book_named_after_the_program_gets_its_default_cache(self):
        book = self.folder / "ai-translator-demo.txt"
        book.write_text("他走了。\n", encoding="utf-8")
        status, output = self.run_command(book)
        self.assertEqual(status, 0, output)

    def test_a_state_file_named_after_the_program_is_accepted(self):
        book = self.folder / "book.txt"
        book.write_text("他走了。\n", encoding="utf-8")
        status, output = self.run_command(book, "--state", str(self.folder / ".ai-translator-state.sqlite3"))
        self.assertEqual(status, 0, output)

    def test_the_publisher_names_stay_reserved(self):
        book = self.folder / "book.txt"
        book.write_text("x", encoding="utf-8")
        for name in (".ai-translator-tmp-0123456789abcdef-x", ".ai-translator-stage-ab-0",
                     ".ai-translator-transaction-" + "0" * 32 + ".json", ".ai-translator-k3j_9x2a"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "зарезервировано"):
                validate_job_paths([book], self.folder / name, [], False)


class Big5Tests(TestCase):
    def test_big5_reads_the_cp950_additions_and_keeps_plain_big5_text(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        extended = folder / "extended.txt"
        extended.write_bytes("他看了碁和裏。\n".encode("cp950"))
        self.assertEqual(read_txt_document(extended, "big5").lines, ["他看了碁和裏。\n"])
        plain = folder / "plain.txt"
        plain.write_bytes("他•走了。\n".encode("big5"))
        self.assertEqual(read_txt_document(plain, "big5").lines, ["他•走了。\n"])
