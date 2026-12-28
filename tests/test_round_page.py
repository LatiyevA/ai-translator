"""Round 420: a translation of a TXT as one page for a browser."""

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
from ai_translator.provider import Usage

TEXTS = {"《雪夜》": "«Снежная ночь»", "作者：林某": "Автор: Линь", "第一卷 山": "Том 1. Горы", "第一章 雪": "Глава 1. Снег", "他来了。": "— Он <пришёл> & ушёл.",
         "衙门很大。": "Ямэнь был огромен.", "第二章 夜": "Глава 2. Ночь", "她走了。": "Она ушла."}


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in json.loads(data)["blocks"]]}


class PageTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book, self.page = self.folder / "book.txt", self.folder / "book.html"
        self.book.write_text("《雪夜》\n作者：林某\n\n第一卷 山\n\n第一章 雪\n\n他来了。\n衙门很大。\n\n第二章 夜\n\n她走了。\n", encoding="utf-8")

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(self.book), "--no-auto-glossary", "-o", str(self.page), "--force", *map(str, arguments)]) or 0, code, output.getvalue())
        return etree.fromstring(self.page.read_bytes(), etree.HTMLParser(encoding="utf-8")) if code == 0 else output.getvalue()

    def test_the_book_is_one_page_with_contents_and_notes(self):
        page = self.run_cli("--footnotes")
        self.assertEqual(page.findtext("head/title"), "Снежная ночь — Линь")
        links = {link.text: link.get("href") for link in page.iterfind(".//nav//a")}
        self.assertEqual(list(links), ["Том 1. Горы", "Глава 1. Снег", "Глава 2. Ночь"])
        self.assertEqual([link.text for link in page.iterfind(".//nav/details/ul/li/ul/li/a")], ["Глава 1. Снег", "Глава 2. Ночь"])
        parts = {f"#{part.get('id')}": part for part in page.iterfind("body/section")}
        self.assertEqual([parts[target][0].text for target in links.values()], list(links))
        chapter = parts[links["Глава 1. Снег"]]
        self.assertEqual("".join(chapter.find("p").itertext()), "—\u00a0Он <пришёл> & ушёл.")
        self.assertIn("управа", "".join(chapter.find("div[@class='note']").itertext()))
        places = {node.get("id") for node in page.iter() if node.get("id")}
        self.assertLessEqual({link.get("href")[1:] for link in page.iter("a")}, places)
        text = self.page.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("<!DOCTYPE html>\n<html"))
        self.assertIn("if (lines[middle].getBoundingClientRect().bottom < 1)", text)

    def test_the_cover_the_name_and_the_original_are_inside(self):
        cover = self.folder / "cover.png"
        cover.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
        page = self.run_cli("--cover", cover, "--title", "Снег", "--bilingual")
        self.assertTrue(page.find(".//header/img").get("src").startswith("data:image/png;base64,iVBOR"))
        self.assertEqual(page.findtext(".//header/h1"), "Снег")
        self.assertIn("她走了。", [line.text for line in page.iterfind(".//p[@class='original']")])

    def test_the_same_book_gives_the_same_page(self):
        self.assertEqual(self.run_cli().findtext(".//header/p"), "Линь")
        again = self.page.read_bytes()
        self.run_cli()
        self.assertEqual(self.page.read_bytes(), again)
