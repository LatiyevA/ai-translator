"""Round 55: EPUB spine pictures and duplicate ids, Russian argparse texts and glossary fields."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import argparse
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.pipeline import parse_glossary
from test_translator import write_epub


def rewrite_opf(source: Path, target: Path, change, extra: dict[str, bytes] | None = None) -> None:
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(target, "w") as changed:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename == "OPS/book.opf":
                data = change(data)
            changed.writestr(entry, data)
        for name, data in (extra or {}).items():
            changed.writestr(name, data)


def texts(book) -> list[str]:
    return [unit.source for section in book.sections for unit in section]


class EpubSpineTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.directory / "source.epub"
        write_epub(self.source)
        self.book = self.directory / "book.epub"

    def test_a_cover_picture_in_the_spine_is_copied_and_the_text_is_read(self):
        for linear in ('linear="no"', ""):
            with self.subTest(linear=linear):
                rewrite_opf(self.source, self.book, lambda data: data.replace(
                    b'<item id="css"', b'<item id="cover" href="cover.jpg" media-type="image/jpeg"/><item id="css"'
                ).replace(b"<spine>", f'<spine><itemref idref="cover" {linear}/>'.encode()),
                    {"OPS/cover.jpg": b"\xff\xd8 picture"})
                book = read_book(self.book)
                self.assertTrue(any("赫敏放下了书。" in text for text in texts(book)))
                output = self.directory / "out.epub"
                book.write(output)
                with zipfile.ZipFile(output) as archive:
                    self.assertEqual(archive.read("OPS/cover.jpg"), b"\xff\xd8 picture")

    def test_a_spine_reference_to_a_missing_item_names_the_broken_reference(self):
        rewrite_opf(self.source, self.book, lambda data: data.replace(b'idref="second"', b'idref="zz"'))
        try:
            self.assertEqual(("zz",), read_book(self.book).absent)
        except ValueError as error:
            self.assertIn("'zz', которого нет в manifest", str(error))

    def test_a_duplicate_manifest_id_is_refused(self):
        rewrite_opf(self.source, self.book, lambda data: data.replace(b'id="second"', b'id="first"'))
        with self.assertRaises(ValueError) as caught:
            read_book(self.book)
        self.assertIn("повторяется id 'first'", str(caught.exception))


class CliTextTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.book = self.directory / "b.txt"
        self.book.write_text("第一章\n哈利来了。\n", encoding="utf-8")

    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                status = cli(list(map(str, args)))
            except SystemExit as exc:
                status = exc.code
        return status, stdout.getvalue(), stderr.getvalue()

    def test_argparse_errors_and_help_are_in_russian(self):
        for args, expected in (
            (("translate", self.book, "--parallel", "abc"), "параметр --parallel: недопустимое значение 'abc'"),
            (("translate",), "не хватает обязательных аргументов: КНИГА"),
            (("translate", self.book, "--provider", "deepl"), "недопустимое значение 'deepl'"),
            (("inspect", self.book, "--max-calls", "3"), "неизвестные аргументы: --max-calls 3. Параметр --max-calls есть у команд translate, sample, glossary."),
            (("sample", self.book, "--footnotes"), "Параметр --footnotes есть у команды translate."),
            (("translate", self.book, "--partal"), "неизвестные аргументы: --partal. Может быть, --partial?"),
            (("translate", self.book, "--zzz"), "неизвестные аргументы: --zzz\n"),
        ):
            with self.subTest(args=args):
                status, _, stderr = self.invoke(*args)
                self.assertEqual(status, 2)
                self.assertIn(expected, stderr)
                self.assertIn("ошибка:", stderr)
                self.assertNotIn("error:", stderr)
        status, stdout, _ = self.invoke("join", "--help")
        self.assertEqual(status, 0)
        for heading in ("использование:", "аргументы:", "параметры:", "показать эту справку и выйти"):
            self.assertIn(heading, stdout)
        self.assertNotIn("usage:", stdout)

    def test_json_events_carry_the_russian_message(self):
        status, stdout, _ = self.invoke("translate", "--json-events", self.book, "--parallel", "abc")
        self.assertEqual(status, 2)
        self.assertIn("недопустимое значение", json.loads(stdout)["message"])

    def test_argparse_is_left_as_it_was_for_other_programs(self):
        self.invoke("translate", "--help")
        parser = argparse.ArgumentParser(prog="other")
        self.assertIn("usage:", parser.format_help())


class GlossaryFieldTests(TestCase):
    def test_an_unknown_field_is_named(self):
        with self.assertRaises(ValueError) as caught:
            parse_glossary(json.dumps({"李明": {"ru": "Ли Мин", "form": ["Ли Мина"]}}, ensure_ascii=False))
        self.assertIn("Неизвестное поле 'form' у '李明'", str(caught.exception))

    def test_a_missing_rendering_is_named(self):
        with self.assertRaises(ValueError) as caught:
            parse_glossary(json.dumps({"李明": {"forms": ["Ли Мина"]}}, ensure_ascii=False))
        self.assertIn("в поле ru непустую строку", str(caught.exception))
