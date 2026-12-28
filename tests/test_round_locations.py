"""Round 29: a batch is named by its book number, an encoding by any spelling, and a cut UTF-16 file is read."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.txt_reading import read_txt_document
from ai_translator.provider import Usage

PARAGRAPHS = ["哈利推开门走进房间。", "赫敏坐在窗边看书。", "罗恩在厨房里做饭。", "海格站在门口等着。"]


class Backend:
    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        # A Chinese "translation" of a term is rejected every time.
        text = payload["blocks"][0]["text"]
        return {"entries": [{"zh": text[:2], "ru": text[:2]}]}


class Base(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def run_command(self, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli([str(argument) for argument in arguments])
        return status, stdout.getvalue(), stderr.getvalue()


class GlossaryLocationTests(Base):
    def test_a_rejected_glossary_answer_names_the_batch_by_its_number_in_the_book(self):
        book = self.folder / "book.txt"
        book.write_text("\n\n".join(paragraph * 30 for paragraph in PARAGRAPHS) + "\n", encoding="utf-8")
        config = self.folder / "config.toml"
        config.write_text("batch_chars = 400\n", encoding="utf-8")
        status, _, error = self.run_command("sample", book, "--config", config, "--start-batch", "3", "--batches", "2",
                                            "--state", self.folder / "cache.db", "-o", self.folder / "sample.txt")
        self.assertEqual(status, 1)
        self.assertIn("Пакет 3 из 4, начало: «罗恩在厨房里做饭。罗恩", error)


class EncodingTests(Base):
    def test_another_spelling_of_the_same_encoding_keeps_the_chapter_reference(self):
        book = self.folder / "book.txt"
        book.write_bytes("第一章\n哈利推开门。\n\n第二章\n赫敏笑了。\n".encode("gbk"))
        status, output, error = self.run_command("inspect", book, "--encoding", "GBK", "--list-chapters",
                                                 "--json-events")
        self.assertEqual(status, 0, error)
        reference = json.loads(output.splitlines()[0])["chapters"][1]["reference"]
        for spelling in ("gbk", "GB18030", "936"):
            with self.subTest(spelling=spelling):
                status, _, error = self.run_command("inspect", book, "--encoding", spelling, "--for", "sample",
                                                    "--chapter", reference)
                self.assertEqual(status, 0, error)

    def test_a_utf16_file_cut_in_half_a_character_is_read(self):
        book = self.folder / "book.txt"
        for codec in ("utf-16", "utf-32"):
            with self.subTest(codec=codec):
                book.write_bytes("第一章\n他走了。\n".encode(codec)[:-1])
                self.assertEqual("".join(read_txt_document(book).lines), "第一章\n他走了。")

    def test_a_file_cut_in_half_a_character_is_read_with_an_explicit_encoding_too(self):
        book = self.folder / "book.txt"
        for codec in ("utf-16-le", "utf-32-be", "utf-8", "gb18030", "big5"):
            with self.subTest(codec=codec):
                book.write_bytes("第一章\n他走了。\n".encode(codec)[:-1])
                self.assertEqual("".join(read_txt_document(book, codec).lines), "第一章\n他走了。")

    def test_a_damaged_utf16_file_does_not_suggest_removing_an_option_that_was_not_given(self):
        book = self.folder / "book.txt"
        book.write_bytes("第一章\n".encode("utf-16") + b"\x00\xd8\x41\x00" + "他走了。\n".encode("utf-16-le"))
        with self.assertRaises(ValueError) as caught:
            read_txt_document(book)
        self.assertIn("метки UTF-16", str(caught.exception))
        self.assertNotIn("--encoding", str(caught.exception))
