"""Round 10: large books stay fast, more Chinese numerals are understood, damaged books fail before translation."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import time
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from ai_translator import formats, styles
from ai_translator.formats import read_book
from ai_translator.numerals import numeric_verdict
from ai_translator.pipeline import Piece, _translations, expand_glossary, parse_glossary

CONTAINER = (b'<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             b'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             b'</rootfiles></container>')


def package(manifest: str, spine: str) -> str:
    return ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
            'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x'
            '</dc:identifier><dc:title>测试书</dc:title><dc:language>zh</dc:language></metadata>'
            f'<manifest>{manifest}</manifest><spine>{spine}</spine></package>')


def page(body: str) -> str:
    return ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>页</title>'
            f'</head><body>{body}</body></html>')


class Round10Tests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def epub(self, files: dict[str, str | bytes], name: str = "book.epub") -> Path:
        path = self.directory / name
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
            archive.writestr("META-INF/container.xml", CONTAINER)
            for item, content in files.items():
                archive.writestr(f"OEBPS/{item}", content.encode() if isinstance(content, str) else content)
        return path

    def test_headings_of_a_document_are_indexed_once_for_all_its_toc_entries(self):
        count = 300
        links = "".join(f'<li><a href="ch1.xhtml#a{i}">第{i}章</a></li>' for i in range(count))
        nav = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
               'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head><body><nav epub:type="toc">'
               f'<ol>{links}</ol></nav></body></html>')
        body = "".join(f'<h2>第{i}章</h2><p>开头<a id="a{i}"></a>正文内容。</p>' for i in range(count))
        items = ('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                 '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>')
        path = self.epub({"content.opf": package(items, '<itemref idref="c1"/>'), "nav.xhtml": nav,
                          "ch1.xhtml": page(body)})
        with mock.patch.object(formats, "_epub_headings", wraps=formats._epub_headings) as headings:
            book = read_book(path, with_chapters=True)
        self.assertEqual(len(book.chapters), count)
        self.assertEqual(book.chapters[7].title, "第7章")
        # Rebuilding the index for every entry made a 2000-chapter book take over half a minute to open.
        self.assertLessEqual(headings.call_count, 3)

    def test_an_unterminated_font_face_rule_neither_hangs_nor_loses_the_embedded_font(self):
        hostile = "@font-face{a " * 16000
        started = time.perf_counter()
        styles._horizontal_css(hostile)
        self.assertLess(time.perf_counter() - started, 5)
        css = "p{font-family:'宋体',serif} @font-face{font-family:'宋体';src:url(a.ttf)"
        self.assertEqual(styles._horizontal_css(css), "p{font-family:serif} @font-face{font-family:'宋体';src:url(a.ttf)")

    def test_a_damaged_image_is_reported_when_the_book_is_opened(self):
        image = os.urandom(20000)
        path = self.epub({"content.opf": package(
            '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="i" href="i.png" media-type="image/png"/>', '<itemref idref="c1"/>'),
            "ch1.xhtml": page('<p>中文段落。</p><img src="i.png" alt=""/>'), "i.png": image})
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("OEBPS/i.png")
        data = bytearray(path.read_bytes())
        data[info.header_offset + 30 + len(info.filename) + 5000] ^= 0xFF
        path.write_bytes(bytes(data))
        with self.assertRaisesRegex(ValueError, "OEBPS/i.png в EPUB повреждён"):
            read_book(path, with_chapters=True)

    def test_decimal_numbers_and_old_tens_are_read(self):
        for source, translation in (("三十五点六", "35,6"), ("零点五", "0,5"), ("五点五", "5,5"), ("一千点五", "1 000,5"),
                                    ("廿五", "25"), ("卅", "30"), ("卌", "40"), ("第廿五章", "25"),
                                    ("廿五日", "25"), ("三分之一", "1/3")):
            with self.subTest(source=source):
                self.assertIs(numeric_verdict(source, translation), True)
        self.assertIs(numeric_verdict("五点五", "5:05"), True)
        self.assertIs(numeric_verdict("五点五", "5,6"), False)
        # A different fraction in digits is a wrong value; one in words is left to proofreading.
        self.assertIs(numeric_verdict("三分之一", "1/4"), False)
        self.assertIsNone(numeric_verdict("三分之一", "одна треть"))

    def check(self, texts: list[str], answers: list[str], glossary: str) -> None:
        group = [Piece(formats.Unit(text, lambda value: None), text, True, True, 0, 0) for text in texts]
        known = expand_glossary(parse_glossary(glossary))
        hints = {key: value["ru"] if isinstance(value, dict) else value for key, value in known.items()
                 if any(key in text for text in texts)}
        strict = {key: value for key, value in known.items() if isinstance(value, dict) and key in hints}
        response = {"translations": [{"id": index, "text": answer} for index, answer in enumerate(answers, 1)]}
        _translations(response, group, hints, strict, [])

    def test_a_latin_strict_term_inside_a_longer_word_is_not_required(self):
        self.check(["他打开了EMAIL，看见EMAIL里写着明天见面的时间和地点。"],
                   ["Он открыл EMAIL и увидел в нём время и место завтрашней встречи."],
                   '{"AI": {"ru": "ИИ"}}')

    def test_a_latin_strict_term_on_its_own_is_still_required(self):
        from ai_translator.pipeline import InvalidAnswer
        with self.assertRaisesRegex(InvalidAnswer, "ИИ"):
            self.check(["他说AI很聪明，AI明天还会再来帮助大家。"],
                       ["Он сказал, что программа очень умная и завтра снова всем поможет."],
                       '{"AI": {"ru": "ИИ"}}')

    def test_a_hidden_cache_planted_as_a_link_is_refused(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout

        from ai_translator.cli import main as cli
        source = self.directory / "book.txt"
        source.write_text("第一章\n她轻轻地推开门。\n", encoding="utf-8")
        elsewhere = self.directory / "elsewhere"
        elsewhere.mkdir()
        try:
            os.symlink(elsewhere / "planted.db", self.directory / ".book.txt.ai-translator.sqlite3")
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available")
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            status = cli(["inspect", str(source)])
        self.assertEqual(status, 1)
        self.assertIn("символической ссылкой", stderr.getvalue())
        self.assertEqual(list(elsewhere.iterdir()), [])
