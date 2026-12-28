"""The pictures of a saved web page get into the translation, and a DOCX of the web Word or of the strict kind is read."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import base64
import zipfile
from email.message import EmailMessage
from unittest import TestCase

import test_round_illustrated as illustrated
from test_round_own_cover import W
from test_round_pictures import COVER, LAKE, MAP, png

from ai_translator.drawn import own_pictures
from ai_translator.webpage import every_line

ONE = "<h1>第一章 湖</h1><p>他来到湖边。<br><img src='{0}'></p><p>水面很平静。</p>"
TWO = "<h1>第二章 路</h1><img src='x.png' data-src='{1}'><p>他打开地图。</p>"


class Borrowed(TestCase):
    """The helpers without the tests that go with them."""

    CHAPTERS, word = illustrated.IllustratedTests.CHAPTERS, illustrated.IllustratedTests.word
    setUp, translated = illustrated.IllustratedTests.setUp, illustrated.IllustratedTests.translated


class PagePicturesTests(Borrowed):
    def page(self, lake: str, map_: str) -> str:
        return f"<html><body><div class='nav'><img src='logo.png'></div><div id='content'>{(ONE + TWO).format(lake, map_)}</div></body></html>"

    def test_a_page_with_its_folder(self) -> None:
        path = self.folder / "湖.html"
        path.with_name("湖_files").mkdir()
        for name, data in (("湖_files/a b.png", LAKE.data), ("湖_files/map.png", MAP.data), ("logo.png", png(90, 90, 7))):
            (self.folder / name).write_bytes(data)
        path.write_text(self.page("湖_files/a%20b.png?w=1", "./湖_files/map.png"), encoding="utf-8")
        self.assertEqual(self.CHAPTERS, self.translated(path)[1])

    def test_pictures_written_in_the_page(self) -> None:
        path = self.folder / "湖.html"
        path.write_text(self.page(*(f"data:image/png;base64,{base64.b64encode(picture.data).decode()}" for picture in (LAKE, MAP))), encoding="utf-8")
        self.assertEqual(self.CHAPTERS, self.translated(path)[1])

    def test_a_page_in_one_file(self) -> None:
        path, message = self.folder / "湖.mhtml", EmailMessage()
        message.set_content(self.page("https://x.example/lake.png", "cid:map@x"), subtype="html")
        message.make_related()
        message.add_related(LAKE.data, "image", "png", headers=["Content-Location: https://x.example/lake.png"])
        message.add_related(MAP.data, "image", "png", cid="<map@x>")
        path.write_bytes(message.as_bytes())
        self.assertEqual(self.CHAPTERS, self.translated(path)[1])

    def test_a_folder_of_pages(self) -> None:
        chapters = self.folder / "книга"
        chapters.mkdir()
        (chapters / "p").mkdir()
        (chapters / "p" / "lake.png").write_bytes(LAKE.data)
        (chapters / "p" / "map.png").write_bytes(MAP.data)
        (chapters / "1.html").write_text(f"<html><body>{ONE.format('p/lake.png')}</body></html>", encoding="utf-8")
        (chapters / "2.html").write_text(f"<html><body>{TWO.format('', 'p/map.png')}</body></html>", encoding="utf-8")
        self.assertEqual(self.CHAPTERS, self.translated(chapters)[1])
        with zipfile.ZipFile(archive := self.folder / "архив.zip", "w") as packed:
            for path in chapters.rglob("*.*"):
                packed.write(path, path.relative_to(chapters))
        self.assertEqual(self.CHAPTERS, self.translated(archive)[1])

    def test_nothing_is_taken_from_elsewhere(self) -> None:
        (self.folder / "secret.png").write_bytes(LAKE.data)
        inside = self.folder / "inside"
        inside.mkdir()
        path = inside / "湖.html"
        for address in ("../secret.png", str(self.folder / "secret.png"), "https://x.example/lake.png", "a" * 5000, "a\0b", "data:image/png;base64,???", "data:image/png,x", "."):
            with self.subTest(address[:20]):
                path.write_text(self.page(address, "none.png").replace("\0", "&#1;"), encoding="utf-8")
                self.assertEqual([], own_pictures(path))


class WordPartsTests(Borrowed):
    def test_the_text_under_another_name(self) -> None:
        path = self.word("第一章 湖", "他来到|lake|湖边。", "水面很平静。", "第二章 路", "map", "他打开地图。")
        moved = self.folder / "other.docx"
        with zipfile.ZipFile(path) as old, zipfile.ZipFile(moved, "w") as new:
            for name in old.namelist():
                new.writestr(name.replace("document.xml", "document2.xml"), old.read(name))
            new.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="a" '
                         'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="/word/document2.xml"/></Relationships>')
        self.assertEqual(self.CHAPTERS, self.translated(moved)[1])

    def test_other_names_of_the_same_format(self) -> None:
        path = self.word("第一章 湖", "他来到|lake|湖边。", "水面很平静。", "第二章 路", "map", "他打开地图。")
        for suffix in (".docm", ".dotx", ".dotm", ".doc"):
            with self.subTest(suffix):
                other = path.with_suffix(suffix)
                other.write_bytes(path.read_bytes())
                self.assertEqual(self.CHAPTERS, self.translated(other)[1])
                path.with_suffix(".txt").unlink()

    def test_the_strict_kind_and_the_hyphen_that_stays(self) -> None:
        path = self.folder / "strict.docx"
        namespace = W.split('xmlns:w="')[1].split('"')[0]
        body = '<w:document xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main"><w:body><w:p><w:r><w:t>十</w:t><w:noBreakHyphen/><w:t>二点</w:t></w:r></w:p></w:body></w:document>'
        for text in (body, body.replace("http://purl.oclc.org/ooxml/wordprocessingml/main", namespace)):
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("word/document.xml", text)
            self.assertEqual(["十-二点"], every_line(path))


class MarkdownTests(Borrowed):
    TEXT = "# 第一章 湖\n\n他来到湖边。\\\n![湖](img/lake.png \"湖\")\n\n水面很平静。\n\n## 第二章 路\n\n{}\n\n他打开地图。\n"

    def test_the_pictures_beside_the_file(self) -> None:
        (self.folder / "img").mkdir()
        (self.folder / "img" / "lake.png").write_bytes(LAKE.data)
        (self.folder / "my map.png").write_bytes(MAP.data)
        path = self.folder / "湖.md"
        for picture in ("![[my map.png|300]]", "![](my%20map.png)", "![x](<my map.png>)", '<img alt="" src="my%20map.png" width=3>'):
            with self.subTest(picture):
                path.write_text(self.TEXT.format(picture), encoding="utf-8")
                self.assertEqual(self.CHAPTERS, self.translated(path)[1])
                path.with_suffix(".txt").unlink()

    def test_a_picture_before_all_the_text_is_the_cover(self) -> None:
        (self.folder / "cover.png").write_bytes(COVER.data)
        path = self.folder / "湖.md"
        path.write_text("![](cover.png)\n\n# 第一章 湖\n\n他来到湖边。\n", encoding="utf-8")
        self.assertEqual((COVER, [("Глава 1. Озеро", ["Он вышел к озеру."])]), self.translated(path))

    def test_the_title_in_the_head_of_the_file(self) -> None:
        path = self.folder / "湖.md"
        head = "---\ntitle: '湖'\nauthor: 林木\ntags: [x]\n---\n\n"
        path.write_text(head + "第一章 路\n\n他打开地图。\n", encoding="utf-8")
        self.assertEqual(["《湖》", "作者：林木", "第一章 路", "他打开地图。"], [line for line in every_line(path) if line])
        for text in (head + "# 湖\n\n他打开地图。\n", head.replace("湖", "Lake") + "他打开地图。\n"):
            path.write_text(text, encoding="utf-8")
            self.assertNotIn("作者：林木", every_line(path))


class RichTextTests(Borrowed):
    def test_the_pictures_of_an_rtf(self) -> None:
        def said(text: str) -> str:
            return "".join(f"\\u{ord(char)} ?" for char in text)

        def drawn(data: bytes, kind: str = "pngblip") -> str:
            return f"{{\\pict{{\\*\\picprop{{\\sp x}}}}\\picw90\\pich90\\{kind}\n{data.hex()[:80]}\r\n{data.hex()[80:]}}}"

        for lake, map_ in ((drawn(LAKE.data), drawn(MAP.data)),
                           (f"{{\\*\\shppict{drawn(LAKE.data)}}}{{\\nonshppict{drawn(b'abc', 'wmetafile8')}}}", f"{{\\*\\shppict {drawn(MAP.data)}}}")):
            path = self.folder / "湖.rtf"
            path.write_text(f"{{\\rtf1\\ansi\\uc1 {said('第一章 湖')}\\par {said('他来到')}{lake}{said('湖边。')}\\par {said('水面很平静。')}\\par "
                            f"{said('第二章 路')}\\par {map_}\\par {said('他打开地图。')}\\par}}", encoding="ascii")
            with self.subTest(lake[:12]):
                self.assertEqual(self.CHAPTERS, self.translated(path)[1])
                path.with_suffix(".txt").unlink()
