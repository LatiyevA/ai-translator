"""Regressions for the issues fixed after the December 2026 code review."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import contextlib
import io
import json
import os
import stat
import subprocess
import zipfile
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from unittest import TestCase, main, skipUnless
from unittest.mock import patch

from ai_translator.cli import main as cli
from ai_translator.config import Model, load_config, parse_config
from ai_translator.formats import read_book
from ai_translator.txt_reading import read_txt_document
from ai_translator.numerals import _integer, equivalent_numeric
from ai_translator.pipeline import _sqlite_uri
from ai_translator.provider import ClaudeCode
from ai_translator.publication import write_outputs

CONTAINER = (b'<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
             b'<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
PACKAGE = """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>书名</dc:title><dc:language>zh</dc:language></metadata>
<manifest><item id="c1" href="Text/{chapter}" media-type="application/xhtml+xml"/>{extra}</manifest>
<spine><itemref idref="c1"/></spine></package>"""
CHAPTER = ('<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title>{head}</head>'
           '<body><p>你好，世界。{body}</p></body></html>')


def write_epub(path: Path, *, chapter="ch1.xhtml", extra="", head="", body="", files=(), legacy_names=False):
    entries = [
        ("mimetype", b"application/epub+zip"),
        ("META-INF/container.xml", CONTAINER),
        ("OEBPS/content.opf", PACKAGE.format(chapter=chapter, extra=extra).encode()),
        (f"OEBPS/Text/{chapter}", CHAPTER.format(head=head, body=body).encode()),
        *files,
    ]
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries:
            archive.writestr(name, data, compress_type=zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED)
    if legacy_names:
        # Clear the UTF-8 flag as legacy packers do, leaving UTF-8 bytes that zipfile reads as CP437.
        # True clears it on every entry; a collection of entry indexes clears it only on those.
        raw = bytearray(path.read_bytes())
        for signature, flags in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            start = index = 0
            while (start := raw.find(signature, start)) != -1:
                if legacy_names is True or index in legacy_names:
                    value = int.from_bytes(raw[start + flags:start + flags + 2], "little") & ~0x800
                    raw[start + flags:start + flags + 2] = value.to_bytes(2, "little")
                start += 4
                index += 1
        path.write_bytes(bytes(raw))


def translate_all(book, text="Перевод"):
    for section in book.sections:
        for unit in section:
            unit.replace(text)


class ReviewFixTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.directory = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_fb2_notes_in_the_main_body_are_translated_in_chapter_mode(self):
        source = self.directory / "notes.fb2"
        source.write_text(
            '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">'
            '<body><section><title><p>第一章</p></title><p>雨停了。<a l:href="#n1" type="note">1</a></p>'
            '<section id="n1"><p>这是一个注释。</p></section></section></body></FictionBook>', encoding="utf-8",
        )
        plain = [unit.source for section in read_book(source).sections for unit in section]
        book = read_book(source, with_chapters=True)
        chaptered = [unit.source for section in book.sections for unit in section]
        self.assertEqual(sorted(chaptered), sorted(plain))
        # The note is translated but is not part of the chapter itself.
        chapter_units = [book.sections[s][i].source for s, start, end in book.chapters[0].spans for i in range(start, end)]
        self.assertNotIn("这是一个注释。", chapter_units)
        translate_all(book)
        output = self.directory / "out.fb2"
        book.write(output)
        self.assertNotIn("注释", output.read_text(encoding="utf-8"))

    def test_epub_names_without_the_utf8_flag_are_read_and_kept(self):
        source = self.directory / "legacy.epub"
        image = "OEBPS/Images/图片.png"
        write_epub(source, chapter="第一章.xhtml", body='<img src="../Images/图片.png" alt="x"/>',
                   extra='<item id="img" href="Images/图片.png" media-type="image/png"/>',
                   files=[(image, b"\x89PNG")], legacy_names=True)
        book = read_book(source)
        translate_all(book)
        output = self.directory / "legacy.ru.epub"
        book.write(output)
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertIn(image, names)
            self.assertIn("OEBPS/Text/第一章.xhtml", names)
            self.assertEqual(archive.read(image), b"\x89PNG")
            self.assertIsNone(archive.testzip())

    def test_epub_rejects_names_that_collide_once_read_as_utf8(self):
        source = self.directory / "collision.epub"
        image = "OEBPS/Images/图片.png"
        with self.assertWarns(UserWarning):  # zipfile warns about the deliberate duplicate.
            write_epub(source, files=[(image, b"\x89PNG"), (image, b"other")], legacy_names={5})
        with self.assertRaisesRegex(ValueError, "повторяющиеся имена"):
            read_book(source)

    def test_epub_ignores_missing_or_remote_items_outside_the_spine(self):
        source = self.directory / "extra.epub"
        write_epub(source, extra='<item id="gone" href="Text/gone.xhtml" media-type="application/xhtml+xml"/>'
                                 '<item id="ad" href="https://example.com/ad.xhtml" media-type="application/xhtml+xml"/>')
        self.assertIn("你好，世界。", [unit.source for section in read_book(source).sections for unit in section])

    def test_epub_output_declares_utf8_in_meta_tags(self):
        source = self.directory / "charset.epub"
        write_epub(source, head='<meta http-equiv="Content-Type" content="text/html; charset=gb2312"/>'
                                '<meta charset="GBK"/>')
        book = read_book(source)
        translate_all(book)
        output = self.directory / "charset.ru.epub"
        book.write(output)
        with zipfile.ZipFile(output) as archive:
            chapter = archive.read("OEBPS/Text/ch1.xhtml").decode("utf-8")
        self.assertIn('content="text/html; charset=utf-8"', chapter)
        self.assertIn('charset="utf-8"', chapter)
        self.assertNotIn("gb2312", chapter.lower())

    def test_txt_detects_big5_and_explains_unknown_encodings(self):
        source = self.directory / "book.txt"
        text = "第一章 開始\n他說：「你好，世界。」這是一個很長的故事。\n" * 5
        source.write_bytes(text.encode("big5"))
        document = read_txt_document(source)
        self.assertEqual(document.encoding, "cp950")
        self.assertEqual("".join(document.lines), text)
        simplified = "第一章 开始\n他说：“你好，世界。”这是一个很长的故事。\n" * 5
        source.write_bytes(simplified.encode("gb18030"))
        self.assertEqual(read_txt_document(source).encoding, "gb18030")
        source.write_bytes(text.encode("utf-8") + b"\xff")
        with self.assertRaisesRegex(ValueError, "--encoding"):
            read_txt_document(source)

    def test_config_accepts_a_byte_order_mark(self):
        profile = self.directory / "profile.toml"
        profile.write_bytes(b"\xef\xbb\xbfprovider = \"claude-code\"\n")
        self.assertEqual(load_config(profile, None).provider, "claude-code")
        self.assertEqual(parse_config("\ufeffbatch_chars = 500").batch_chars, 500)

    def test_numeric_answers_tolerate_trailing_punctuation_and_shorthand(self):
        for source, target in (
            ("十五。", "15."), ("十五．", "15"), ("十五……", "15"), ("2020年1月1日。", "01.01.2020."),
            ("三点。", "3:00."), ("中午一点", "13:00"), ("中午十二点", "12:00"), ("一百二", "120"),
            ("两万五", "25000"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(equivalent_numeric(source, target))
        self.assertFalse(equivalent_numeric("十五", "16"))
        self.assertEqual([_integer(value, shorthand=True) for value in ("一百零二", "一千零二十", "一万三千五", "十五")],
                         [102, 1020, 13500, 15])
        # Chapter numbering keeps the strict reading.
        self.assertEqual(_integer("一百二"), 102)

    def test_cli_reports_deep_json_as_an_error_event(self):
        source = self.directory / "book.txt"
        source.write_text("雨\n", encoding="utf-8")
        glossary = self.directory / "deep.json"
        glossary.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
            code = cli(["inspect", "--json-events", "--for", "sample", "--glossary", str(glossary), str(source)])
        self.assertEqual(code, 1)
        events = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(events[-1]["event"], "error")

    def test_claude_code_tolerates_non_utf8_diagnostics(self):
        reply = json.dumps({"type": "result", "subtype": "success", "is_error": False, "structured_output": {"ok": True}})

        def run(args, **kwargs):
            self.assertEqual(kwargs["stderr_errors"], "replace")
            return subprocess.CompletedProcess(args, 0, reply, "\ufffd")

        with patch("ai_translator.provider.shutil.which", return_value="/fake/claude"), patch(
            "ai_translator.provider._run_cli", side_effect=run,
        ):
            self.assertEqual(ClaudeCode(3).complete(Model("sonnet"), "instructions", "{}", {"type": "object"}), {"ok": True})

    def test_sqlite_uri_keeps_windows_shares_readable(self):
        self.assertEqual(_sqlite_uri(PureWindowsPath(r"\\server\share\a b.sqlite3")), "file:////server/share/a%20b.sqlite3")
        self.assertEqual(_sqlite_uri(PureWindowsPath(r"C:\books\a.sqlite3")), "file:///C:/books/a.sqlite3")

    @skipUnless(os.name == "posix", "POSIX file modes")
    def test_outputs_get_normal_permissions_and_keep_existing_ones(self):
        with patch("ai_translator.publication._UMASK", 0o022):
            single = self.directory / "single.txt"
            write_outputs([(single, lambda path: path.write_text("a"))], False)
            self.assertEqual(stat.S_IMODE(single.stat().st_mode), 0o644)
            single.chmod(0o640)
            write_outputs([(single, lambda path: path.write_text("b"))], True)
            self.assertEqual(stat.S_IMODE(single.stat().st_mode), 0o640)
            pair = [self.directory / "a.txt", self.directory / "b.txt"]
            write_outputs([(path, lambda path: path.write_text("c")) for path in pair], False)
            self.assertEqual([stat.S_IMODE(path.stat().st_mode) for path in pair], [0o644, 0o644])


if __name__ == "__main__":
    main()
