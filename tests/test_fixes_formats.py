"""Regressions for the format and publication findings of the December 2026 QA review (F-*, FI-*, R-5)."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import contextlib
import errno
import io
import json
import os
import unicodedata
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main, skipUnless
from unittest.mock import patch

from lxml import etree

from ai_translator import publication
from ai_translator.cli import main as cli
from ai_translator.formats import _check_epub_directory, read_book, read_chapters
from ai_translator.txt_reading import read_txt_document
from ai_translator.txt_structure import txt_auto_title, txt_number_gaps
from ai_translator.paths import default_output
from ai_translator.publication import check_publication, exclusive_lock, write_outputs

CONTAINER = (b'<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
             b'<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
NAV = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
       'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head><body>'
       '<nav epub:type="toc"><h1>目录</h1><ol>{items}</ol></nav>'
       '<nav epub:type="landmarks"><ol><li><a epub:type="bodymatter" href="c0.xhtml">正文</a></li></ol></nav>'
       '</body></html>')


def xhtml(body: str, head: str = "", prolog: str = '<?xml version="1.0" encoding="utf-8"?>', doctype: str = "") -> str:
    return (f'{prolog}{doctype}<html xmlns="http://www.w3.org/1999/xhtml"><head><title>章</title>{head}</head>'
            f'<body>{body}</body></html>')


def write_epub(path: Path, chapters, *, nav_in_spine=True, metadata="", manifest="", spine_attributes="",
               guide="", files=(), names=None, mimetype=b"application/epub+zip", raw_names=None):
    """Build a small EPUB 3. chapters is a list of (file name, XHTML text or bytes).

    raw_names maps an ASCII placeholder in entry names to the legacy bytes that a packer stores without the UTF-8 flag.
    """
    names = names or [name for name, _ in chapters]
    items = '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    refs = '<itemref idref="nav"/>' if nav_in_spine else ""
    for index, name in enumerate(names):
        items += f'<item id="c{index}" href="{name}" media-type="application/xhtml+xml"/>'
        refs += f'<itemref idref="c{index}"/>'
    package = (f'<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
               f'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
               f'<dc:identifier id="id">x</dc:identifier><dc:title>测试书</dc:title><dc:language>zh-CN</dc:language>'
               f'{metadata}</metadata><manifest>{items}{manifest}</manifest><spine{spine_attributes}>{refs}</spine>'
               f'{guide}</package>')
    toc = "".join(f'<li><a href="{name}">第{index + 1}章 标题</a></li>' for index, name in enumerate(names))
    entries = []
    if mimetype is not None:
        entries.append(("mimetype", mimetype))
    entries += [("META-INF/container.xml", CONTAINER), ("OEBPS/content.opf", package.encode()),
                ("OEBPS/nav.xhtml", NAV.format(items=toc).encode())]
    entries += [(f"OEBPS/{name}", data.encode() if isinstance(data, str) else data) for name, data in chapters]
    entries += list(files)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    if raw_names:
        content = path.read_bytes()
        for placeholder, raw in raw_names.items():
            assert len(placeholder) == len(raw)
            content = content.replace(placeholder.encode("ascii"), raw)
        path.write_bytes(content)


def sources(book):
    return [[unit.source for unit in section] for section in book.sections]


def translate_all(book, text="Перевод"):
    for section in book.sections:
        for unit in section:
            markers = sorted(unit.markup_markers, key=lambda marker: int(marker[2:-1]))
            unit.replace(text + "".join(markers))


def has_han(text: str) -> bool:
    return any("一" <= char <= "鿿" for char in text)


class FormatFixTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.directory = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def translated_epub(self, source: Path, *, with_chapters=False) -> Path:
        book = read_book(source, with_chapters=with_chapters)
        translate_all(book)
        output = self.directory / "out.epub"
        book.write(output)
        return output

    # F-1, FI-1, R-5
    def test_navigation_is_translated_with_chapters_and_comes_after_the_story(self):
        source = self.directory / "nav.epub"
        write_epub(source, [("c0.xhtml", xhtml("<h1>第1章 标题</h1><p>他走了。</p>")),
                            ("c1.xhtml", xhtml("<h1>第2章 标题</h1><p>她来了。</p>"))])
        plain = read_book(source)
        catalogued = read_book(source, with_chapters=True)
        # The chapter catalog does not change which blocks are translated, nor their order.
        self.assertEqual(sources(plain), sources(catalogued))
        self.assertEqual([chapter.title for chapter in catalogued.chapters], ["第1章 标题", "第2章 标题"])
        flat = [text for section in sources(plain) for text in section]
        self.assertIn("正文", flat)
        # The table of contents comes last, so a sample starts with the story. The entries that repeat a heading take its words and are not asked for.
        self.assertEqual(sources(plain)[-1], ["目录", "正文"])
        self.assertEqual(flat[:2], ["测试书", "目录"])
        self.assertEqual(flat[2:4], ["章", "第1章 标题"])
        with zipfile.ZipFile(self.translated_epub(source, with_chapters=True)) as archive:
            navigation = archive.read("OEBPS/nav.xhtml").decode()
        self.assertFalse(has_han(navigation), navigation)
        self.assertIn('href="c1.xhtml"', navigation)

    # F-2, FI-2
    def test_txt_encoding_detection_prefers_clean_decodings_and_refuses_garbage(self):
        cantonese = "第一章 茶樓\n佢哋喺茶樓食緊點心，講咗好多嘢。我哋都唔知佢嘅諗法㗎。\n" * 5
        cases = {
            "gb.txt": ("第一章 雨夜\n李明站在窗前，看着外面的雨。\n" * 5, "gb18030"),
            "big5.txt": ("第一章 雨夜\n龍與鳳凰在雲中飛翔，萬物復甦。\n" * 5, "cp950"),
            "hk.txt": (cantonese, "big5hkscs"),
        }
        for name, (text, encoding) in cases.items():
            with self.subTest(name):
                path = self.directory / name
                path.write_bytes(text.encode(encoding))
                document = read_txt_document(path)
                self.assertEqual(document.encoding, encoding)
                self.assertEqual("".join(document.lines), text)
                self.assertEqual(read_book(path).encoding, encoding)
        # Bytes that decode only into private-use characters need an explicit encoding.
        noise = self.directory / "noise.txt"
        noise.write_bytes(bytes([0xA1, 0x80]) * 200)
        with self.assertRaisesRegex(ValueError, "--encoding"):
            read_txt_document(noise)

    def test_inspect_reports_the_detected_txt_encoding(self):
        source = self.directory / "hk.txt"
        source.write_bytes("佢哋喺茶樓食緊點心。\n講咗好多嘢。\n".encode("big5hkscs"))
        stdout = io.StringIO()
        with patch.dict(os.environ, {"HOME": str(self.directory)}), contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli(["inspect", "--json-events", "--for", "sample", "--sample-boundaries", str(source)])
        self.assertEqual(code, 0, stdout.getvalue())
        events = {event["event"]: event for event in map(json.loads, stdout.getvalue().splitlines())}
        self.assertEqual(events["inspection"]["encoding"], "big5hkscs")
        self.assertIn("Кодировка TXT: big5hkscs. Начало: 佢哋喺茶樓食緊點心。", events["inspection"]["message"])

    # F-3, FI-4
    def test_fb2_and_xhtml_with_a_legacy_declaration_use_its_superset(self):
        text = '<?xml version="1.0" encoding="{0}"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">' \
               '<body><section><p>王喆和李堃走了。</p></section></body></FictionBook>'
        for declared, codec in (("gb2312", "gb18030"), ("GBK", "gb18030"), ("big5", "big5hkscs")):
            with self.subTest(declared):
                source = self.directory / f"{declared}.fb2"
                source.write_bytes(text.format(declared).encode(codec))
                book = read_book(source)
                self.assertEqual(sources(book), [["王喆和李堃走了。"]])
                translate_all(book)
                output = self.directory / f"{declared}.ru.fb2"
                book.write(output)
                self.assertTrue(output.read_bytes().startswith(b"<?xml version='1.0' encoding='UTF-8'?>"))
        chapter = xhtml("<p>王喆来了。</p>", prolog='<?xml version="1.0" encoding="gb2312"?>',
                        head='<meta http-equiv="Content-Type" content="text/html; charset=gb2312"/>')
        source = self.directory / "gbk.epub"
        write_epub(source, [("c0.xhtml", chapter.encode("gb18030"))])
        self.assertIn(["章", "王喆来了。"], sources(read_book(source)))

    # F-4, FI-5
    def test_ruby_annotations_over_chinese_are_dropped(self):
        source = self.directory / "ruby.epub"
        write_epub(source, [("c0.xhtml", xhtml("<p>前<ruby>汉<rp>(</rp><rt>hàn</rt><rp>)</rp>字<rt>zì</rt></ruby>后"
                                               "<ruby>abc<rt>拼</rt></ruby></p>"))])
        book = read_book(source)
        visible = [unit.visible_text(unit.source) for section in book.sections for unit in section]
        self.assertIn("前汉字后abc", visible)
        with zipfile.ZipFile(self.translated_epub(source)) as archive:
            chapter = archive.read("OEBPS/c0.xhtml").decode()
        self.assertNotIn("hàn", chapter)
        self.assertNotIn("<rp>", chapter)
        # A ruby over non-Chinese text keeps its annotation.
        self.assertIn("<rt>拼</rt>", chapter)
        # A <ruby> with nothing above its words is not valid, so the Russian words get a plain <span>.
        self.assertEqual(chapter.count("<ruby>"), 1)
        self.assertIn("<span>", chapter)

    # F-5, F-6, FI-10
    def test_gbk_and_decomposed_zip_names_match_the_manifest(self):
        gbk = self.directory / "gbk.epub"
        write_epub(gbk, [("XXXXXX.xhtml", xhtml("<p>他走了。</p>"))], names=["第一章.xhtml"],
                   raw_names={"XXXXXX.xhtml": "第一章.xhtml".encode("gbk")})
        with zipfile.ZipFile(gbk) as archive:
            self.assertNotIn("OEBPS/第一章.xhtml", archive.namelist())
        self.assertIn(["章", "他走了。"], sources(read_book(gbk)))
        with zipfile.ZipFile(self.translated_epub(gbk)) as archive:
            self.assertIn("OEBPS/第一章.xhtml", archive.namelist())

        decomposed = unicodedata.normalize("NFD", "café.xhtml")
        nfd = self.directory / "nfd.epub"
        write_epub(nfd, [(decomposed, xhtml("<p>她来了。</p>"))], names=["café.xhtml"])
        self.assertIn(["章", "她来了。"], sources(read_book(nfd)))

    def test_cp437_names_that_are_not_chinese_stay_unchanged(self):
        source = self.directory / "dos.epub"
        write_epub(source, [("cafX.xhtml", xhtml("<p>她来了。</p>"))], names=["café.xhtml"],
                   raw_names={"cafX.xhtml": b"caf\x82.xhtml"})
        self.assertIn(["章", "她来了。"], sources(read_book(source)))

    # F-7, FI-6, FI-13
    def test_empty_elements_cdata_and_untouched_documents_survive_the_rewrite(self):
        script = "<script><![CDATA[ if (a < b) { go(); } ]]></script>"
        untouched = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head>'
                     '<title>Notes</title></head><body><p>Only English here.<br/></p></body></html>')
        source = self.directory / "markup.epub"
        write_epub(source, [("c0.xhtml", xhtml('<p><a id="p5"/>雨停了。<br/></p><div class="x"/>', head=script)),
                            ("c1.xhtml", untouched)])
        with zipfile.ZipFile(self.translated_epub(source)) as archive:
            chapter = archive.read("OEBPS/c0.xhtml").decode()
            copied = archive.read("OEBPS/c1.xhtml").decode()
        self.assertIn('<a id="p5"></a>', chapter)
        self.assertIn('<div class="x"></div>', chapter)
        self.assertIn("<br/>", chapter)
        self.assertIn("<![CDATA[ if (a < b) { go(); } ]]>", chapter)
        self.assertEqual(copied, untouched)

    # F-8, FI-7
    def test_vertical_right_to_left_layout_and_chinese_fonts_are_neutralized(self):
        css = ('@font-face { font-family: "宋体"; src: url(song.ttf); }\n'
               'body { -epub-writing-mode: vertical-rl; writing-mode: vertical-rl; font-family: "宋体", SimSun; }\n'
               'h1 { font-family: 黑体, "Georgia"; } .x { -ms-writing-mode: tb-rl; }\n')
        source = self.directory / "vertical.epub"
        write_epub(source, [("c0.xhtml", xhtml('<p style="writing-mode: vertical-rl">雨停了。</p>',
                                               head='<style>p { writing-mode: vertical-rl }</style>'))],
                   manifest='<item id="css" href="style.css" media-type="text/css"/>',
                   spine_attributes=' page-progression-direction="rtl"',
                   metadata='<meta name="primary-writing-mode" content="vertical-rl"/>',
                   files=[("OEBPS/style.css", css.encode())])
        with zipfile.ZipFile(self.translated_epub(source)) as archive:
            package = archive.read("OEBPS/content.opf").decode()
            chapter = archive.read("OEBPS/c0.xhtml").decode()
            stylesheet = archive.read("OEBPS/style.css").decode()
        self.assertIn('page-progression-direction="ltr"', package)
        self.assertIn('content="horizontal-lr"', package)
        self.assertNotIn("vertical-rl", chapter)
        self.assertNotIn("vertical-rl", stylesheet)
        self.assertIn("-epub-writing-mode: horizontal-tb", stylesheet)
        self.assertIn("-ms-writing-mode: lr-tb", stylesheet)
        self.assertIn("font-family: serif;", stylesheet)
        self.assertIn('font-family: "Georgia";', stylesheet)
        # The embedded font keeps its declared name, so rules that use it still find it.
        self.assertIn('@font-face { font-family: "宋体";', stylesheet)

    # F-9, FI-8
    def test_txt_recognizes_common_chinese_chapter_headings(self):
        headings = ["序章 开端", "楔子", "第一章 风起", "第二章·石门", "第三章《夜》", "第四章「雨」", "第五章，开始",
                    "第六章～", "第七章风起云涌", "第八章_终", "第九章－归来", "第十章–归来", "第十一章", "卷二 天下",
                    "番外一 春", "尾声", "Chapter 12 雨"]
        source = self.directory / "headings.txt"
        source.write_text("".join(f"{heading}\n他走了很远很远的路。\n" for heading in headings), encoding="utf-8")
        chapters = read_chapters(source, None)
        self.assertEqual([chapter.title for chapter in chapters], headings)
        self.assertEqual(chapters, read_book(source, with_chapters=True).chapters)
        for sentence in ("第二章里他才明白", "第三章讲的是他。", "序言。", "卷起袖子开始干活"):
            self.assertIsNone(txt_auto_title(sentence), sentence)
        self.assertEqual(txt_number_gaps({1: "第一章风起", 3: "第三章归来"}), [(3, 1, 3)])

    # FI-9
    def test_hard_wrapped_txt_lines_are_joined_into_paragraphs(self):
        sentence = "他沿着山路一直往前走雨越下越大衣服都湿透了"  # 22 characters, no closing punctuation
        paragraph = [sentence, sentence, "最后他终于到了家。"]
        lines = ["第一章 雨夜"] + [("　　" if index == 0 else "") + line
                                   for _ in range(12) for index, line in enumerate(paragraph)]
        source = self.directory / "wrapped.txt"
        source.write_text("\n".join(lines) + "\n", encoding="utf-8")
        book = read_book(source, with_chapters=True)
        units = book.sections[0]
        self.assertEqual(units[0].source, "第一章 雨夜")
        self.assertEqual(units[1].source, sentence * 2 + "最后他终于到了家。")
        self.assertEqual(len(units), 13)
        self.assertEqual([chapter.unit_count for chapter in book.chapters], [13])
        translate_all(book, "Абзац.")
        output = self.directory / "wrapped.ru.txt"
        book.write(output)
        self.assertEqual(output.read_text(encoding="utf-8"), "Абзац.\n" + "　　Абзац.\n" * 12)

        ordinary = self.directory / "ordinary.txt"
        ordinary.write_text("".join(f"他说了第{index}句话，然后又说了很多别的事情" + "。" * (index % 3) + "\n"
                                    for index in range(40)), encoding="utf-8")
        self.assertEqual(len(read_book(ordinary).sections[0]), 40)

    # F-12, FI-10, FI-11
    def test_epub_errors_are_in_russian_and_name_the_inner_file(self):
        missing = self.directory / "missing.epub"
        write_epub(missing, [("c0.xhtml", xhtml("<p>雨。</p>"))], names=["c0.xhtml", "gone.xhtml", "lost.xhtml"])
        with self.assertRaisesRegex(ValueError, "нет файла OEBPS/gone.xhtml, на который ссылается OEBPS/content.opf"):
            read_book(missing)
        protected = self.directory / "drm.epub"
        write_epub(protected, [("c0.xhtml", bytes(range(256)) * 4)],
                   files=[("META-INF/encryption.xml", b'<encryption xmlns="urn:oasis:names:tc:opendocument:'
                           b'xmlns:container"/>')])
        with self.assertRaisesRegex(ValueError, "OEBPS/c0.xhtml.*DRM"):
            read_book(protected)
        broken = self.directory / "broken.epub"
        write_epub(broken, [("c0.xhtml", "<html><p>雨</html>")])
        with self.assertRaisesRegex(ValueError, "Не удалось разобрать файл OEBPS/c0.xhtml"):
            read_book(broken)
        for name, mimetype in (("newline", b"application/epub+zip\r\n"), ("absent", None)):
            with self.subTest(name):
                path = self.directory / f"{name}.epub"
                write_epub(path, [("c0.xhtml", xhtml("<p>雨停了。</p>"))], mimetype=mimetype)
                self.assertIn(["章", "雨停了。"], sources(read_book(path)))
                with zipfile.ZipFile(self.translated_epub(path)) as archive:
                    self.assertEqual(archive.read("mimetype"), b"application/epub+zip")
        entities = self.directory / "entities.epub"
        write_epub(entities, [("c0.xhtml", xhtml("<p>雨&nbsp;停了&mdash;。</p>", doctype="<!DOCTYPE html>"))])
        self.assertIn(["章", "雨 停了—。"], sources(read_book(entities)))

    def test_epub_spine_accepts_text_html_documents(self):
        source = self.directory / "html.epub"
        write_epub(source, [("c0.xhtml", xhtml("<p>雨停了。</p>"))])
        with zipfile.ZipFile(source) as original, zipfile.ZipFile(self.directory / "typed.epub", "w") as changed:
            for info in original.infolist():
                data = original.read(info)
                if info.filename == "OEBPS/content.opf":
                    data = data.replace(b'href="c0.xhtml" media-type="application/xhtml+xml"',
                                        b'href="c0.xhtml" media-type="text/html"')
                changed.writestr(info, data)
        self.assertIn(["章", "雨停了。"], sources(read_book(self.directory / "typed.epub")))

    # F-14, FI-15
    def test_fb2_authors_series_and_language_variants_are_translated(self):
        source = self.directory / "meta.fb2"
        source.write_text(
            '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info>'
            '<author><first-name>明</first-name><last-name>李</last-name><email>li@example.com</email></author>'
            '<book-title>雨中的信</book-title><lang>zh</lang><sequence name="雨夜系列" number="1"/></title-info>'
            '</description><body xml:lang="cn"><section><p lang="zh_TW">雨停了。</p></section></body></FictionBook>',
            encoding="utf-8",
        )
        book = read_book(source)
        self.assertEqual(sources(book)[0], ["雨中的信", "明⟦A1⟧李", "雨夜系列"])
        translate_all(book)
        book.sections[0][1].replace("Мин⟦A1⟧Ли")
        output = self.directory / "meta.ru.fb2"
        book.write(output)
        root = etree.parse(str(output)).getroot()
        namespace = {"f": "http://www.gribuser.ru/xml/fictionbook/2.0"}
        info = root.find("f:description/f:title-info", namespace)
        self.assertEqual(info.findtext("f:author/f:first-name", namespaces=namespace), "Мин")
        self.assertEqual(info.findtext("f:author/f:last-name", namespaces=namespace), "Ли")
        self.assertEqual(info.findtext("f:author/f:email", namespaces=namespace), "li@example.com")
        self.assertEqual(info.find("f:sequence", namespace).get("name"), "Перевод")
        self.assertEqual(info.findtext("f:lang", namespaces=namespace), "ru")
        original = root.find("f:description/f:src-title-info", namespace)
        self.assertEqual(original.findtext("f:book-title", namespaces=namespace), "雨中的信")
        self.assertEqual(original.findtext("f:lang", namespaces=namespace), "zh")
        self.assertEqual(root.find("f:body", namespace).get("{http://www.w3.org/XML/1998/namespace}lang"), "ru")
        self.assertEqual(root.find(".//f:p", namespace).get("lang"), "ru")

    def test_epub_creator_guide_and_tooltips_are_translated(self):
        source = self.directory / "meta.epub"
        write_epub(source, [("c0.xhtml", xhtml('<p><span title="提示">雨停了。</span><abbr title="缩写">AB</abbr></p>'))],
                   metadata="<dc:creator>李明</dc:creator>",
                   guide='<guide><reference type="toc" title="目录" href="nav.xhtml"/></guide>')
        flat = [text for section in sources(read_book(source)) for text in section]
        for text in ("李明", "提示", "缩写"):
            self.assertIn(text, flat)
        with zipfile.ZipFile(self.translated_epub(source)) as archive:
            package = archive.read("OEBPS/content.opf").decode()
            chapter = archive.read("OEBPS/c0.xhtml").decode()
        self.assertFalse(has_han(package.replace("测试书", "")), package)
        self.assertFalse(has_han(chapter), chapter)

    # FI-16
    def test_zipped_fb2_is_read_and_written_back_as_a_zip(self):
        source = self.directory / "book.fb2.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("book.fb2", '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><body>'
                             '<section><p>雨停了。</p></section></body></FictionBook>')
            archive.writestr("cover.jpg", b"\xff\xd8image")
        self.assertEqual(default_output(source, "translate").name, "book.ru.fb2.zip")
        self.assertEqual(default_output(source, "glossary").name, "book.glossary.json")
        book = read_book(source, with_chapters=True)
        self.assertEqual(sources(book), [["雨停了。"]])
        translate_all(book)
        output = self.directory / "book.ru.fb2.zip"
        book.write(output)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(sorted(archive.namelist()), ["book.fb2", "cover.jpg"])
            self.assertIn("<p>Перевод</p>", archive.read("book.fb2").decode())
            self.assertEqual(archive.read("cover.jpg"), b"\xff\xd8image")

    # FI-18
    def test_private_zipfile_names_used_by_the_directory_check_exist(self):
        for name in ("_EndRecData", "_ECD_ENTRIES_TOTAL", "_ECD_SIZE", "_ECD_LOCATION", "_ECD_SIGNATURE",
                     "stringEndArchive64", "stringEndArchive", "sizeEndCentDir64", "sizeEndCentDir64Locator",
                     "sizeCentralDir", "stringCentralDir"):
            self.assertTrue(hasattr(zipfile, name), name)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("a", b"1")
            archive.comment = b"comment"
        _check_epub_directory(stream)
        self.assertEqual(stream.tell(), 0)


class PublicationFixTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.directory = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def entries(self):
        return sorted(path.name for path in self.directory.iterdir())

    # F-10, FI-12
    @skipUnless(os.name == "posix", "Hard links are used for new files on POSIX only.")
    def test_new_outputs_are_published_without_hard_links(self):
        no_links = PermissionError(errno.EPERM, "Operation not permitted")
        target = self.directory / "book.ru.txt"
        for strategy in ("rename", "reserve"):
            with self.subTest(strategy), patch("os.link", side_effect=no_links):
                with contextlib.ExitStack() as stack:
                    if strategy == "reserve":
                        stack.enter_context(patch.object(publication, "_rename_noreplace", return_value=False))
                    check_publication([target], False)
                    write_outputs([(target, lambda path: path.write_text("готово", encoding="utf-8"))], False)
                    self.assertEqual(target.read_text(encoding="utf-8"), "готово")
                    pair = [self.directory / "pair.ru.txt", self.directory / "pair.glossary.json"]
                    write_outputs([(path, lambda path: path.write_text("1", encoding="utf-8")) for path in pair], False)
                    self.assertTrue(all(path.read_text(encoding="utf-8") == "1" for path in pair))
                    # An existing file is never replaced without --force.
                    with self.assertRaises(FileExistsError):
                        write_outputs([(target, lambda path: path.write_text("новое", encoding="utf-8"))], False)
                    self.assertEqual(target.read_text(encoding="utf-8"), "готово")
                    self.assertEqual(self.entries(), ["book.ru.txt", "pair.glossary.json", "pair.ru.txt"])
                    for path in (target, *pair):
                        path.unlink()

    def test_unsupported_folder_suggests_force(self):
        with patch.object(publication, "_publish_new", side_effect=PermissionError(errno.EPERM, "denied")):
            with self.assertRaisesRegex(ValueError, "--force"):
                check_publication([self.directory / "book.ru.txt"], False)

    # F-11
    @skipUnless(os.name == "posix" and os.fsencode("\udcff") == b"\xff", "Needs bytes file names.")
    def test_two_outputs_in_a_folder_with_a_non_utf8_name(self):
        folder = Path(os.fsdecode(os.fsencode(self.directory) + b"/dir_\xff"))
        try:
            folder.mkdir()
        except OSError as exc:
            self.skipTest(str(exc))
        pair = [folder / "book.ru.txt", folder / "book.glossary.json"]
        write_outputs([(path, lambda path: path.write_text("1", encoding="utf-8")) for path in pair], False)
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ["book.glossary.json", "book.ru.txt"])

    # F-13, FI-14
    def test_lock_and_stale_temporary_files_are_removed(self):
        target = self.directory / "book.ru.txt"
        stale = self.directory / (publication._temporary_prefix(target) + "killed")
        stale.write_bytes(b"partial")
        other = self.directory / ".ai-translator-unrelated"
        other.write_bytes(b"keep")
        write_outputs([(target, lambda path: path.write_text("1", encoding="utf-8"))], False)
        self.assertEqual(self.entries(), [".ai-translator-unrelated", "book.ru.txt"])
        lock = self.directory / "state.lock"
        with exclusive_lock(lock, "занято"):
            self.assertTrue(lock.exists())
            with self.assertRaisesRegex(ValueError, "занято"):
                with exclusive_lock(lock, "занято"):
                    pass
        self.assertFalse(lock.exists())
        with exclusive_lock(lock, "занято"):
            pass
        self.assertFalse(lock.exists())

    @skipUnless(os.name == "posix", "POSIX lock files are removed while they are held.")
    def test_a_lock_on_a_removed_file_is_not_trusted(self):
        lock = self.directory / "state.lock"
        real_flock = __import__("fcntl").flock
        replaced = []

        def flock_then_replace(stream, operation):
            real_flock(stream, operation)
            if not replaced:
                # Another run removes the name after this process opened it, as a finishing holder does.
                replaced.append(True)
                lock.unlink()
                lock.write_bytes(b"")
        with patch("fcntl.flock", side_effect=flock_then_replace):
            with exclusive_lock(lock, "занято"):
                self.assertTrue(lock.exists())
                with self.assertRaisesRegex(ValueError, "занято"):
                    with exclusive_lock(lock, "занято"):
                        pass


if __name__ == "__main__":
    main()
