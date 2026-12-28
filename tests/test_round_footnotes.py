"""Footnotes to the Chinese measures and titles that a translation keeps."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lxml import etree

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage
from ai_translator.realia import Mentions, explained, term_of_user

ANSWERS = {"他等了一个时辰。": "Он ждал целый шичэнь.", "两个时辰后，一个秀才走了十里路。": "Через два шичэня один сюцай прошёл десять ли.",
           "第1章 衙门": "Глава 1. Ямэнь", "他来到衙门。": "Он пришёл в ямэнь.", "衙门": "Ямэнь", "雪": "Снег"}
BOOK = "第1章 衙门\n\n他来到衙门。\n他等了一个时辰。\n两个时辰后，一个秀才走了十里路。\n"
WATCH = "Шичэнь — двенадцатая часть суток, два часа."


class Backend:
    def __init__(self):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        def answer(text):
            for source, translation in ANSWERS.items():
                text = text.replace(source, translation)
            return text.replace("他等了一个⟦A1⟧时辰⟦A2⟧。", "Он ждал целый ⟦A1⟧шичэнь⟦A2⟧.")
        return {"translations": [{"id": block["id"], "text": answer(block["text"])} for block in json.loads(data)["blocks"]]}


class FootnoteTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(pipeline, "provider_backend", lambda *_: Backend()))

    def translate(self, source, output, *more):
        text = io.StringIO()
        with redirect_stdout(text), redirect_stderr(text):
            code = cli(["translate", "--no-auto-glossary", "--footnotes", "--force", "-o", str(self.folder / output), *more, str(source)])
        self.assertEqual(code or 0, 0, text.getvalue())
        return text.getvalue()

    def text_book(self):
        source = self.folder / "book.txt"
        source.write_text(BOOK, encoding="utf-8")
        return source

    def test_a_txt_has_the_note_under_the_paragraph(self):
        report = self.translate(self.text_book(), "out.txt")
        self.assertIn("Сносок добавлено: 4.", report)
        lines = (self.folder / "out.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "Глава 1. Ямэнь")
        self.assertEqual(lines[2:], ["Он пришёл в ямэнь.", "* Ямэнь — управа, присутственное место чиновника.", "Он ждал целый шичэнь.", "* " + WATCH,
                                     "Через два шичэня один сюцай прошёл десять ли.",
                                     "* Сюцай — обладатель младшей учёной степени на государственных экзаменах.", "* Ли — мера длины, около 500 м."])

    def test_a_txt_made_into_an_epub_and_an_fb2(self):
        source = self.text_book()
        self.translate(source, "out.epub", "--bilingual")
        with zipfile.ZipFile(self.folder / "out.epub") as archive:
            page = etree.fromstring(archive.read("OEBPS/part00001.xhtml"))
            self.assertFalse([name for name in archive.namelist() if "\uf8f0".encode() in archive.read(name)])
        notes = page.findall(".//{*}aside")
        self.assertEqual(len(notes), 4)
        self.assertIn(WATCH, "".join(notes[1].itertext()))
        links = [link.get("href") for link in page.iterfind(".//{*}sup/{*}a")]
        self.assertEqual(links, [f"#{note.get('id')}" for note in notes])
        self.translate(source, "out.fb2")
        root = etree.parse(self.folder / "out.fb2").getroot()
        self.assertEqual([body.get("name") for body in root.findall("{*}body")], [None, "notes"])
        self.assertEqual([link.text for link in root.iterfind(".//{*}a")], ["[1]", "[2]", "[3]", "[4]"])
        self.assertEqual({link.get("{http://www.w3.org/1999/xlink}href")[1:] for link in root.iterfind(".//{*}a")},
                         {section.get("id") for section in root.iterfind("{*}body[@name='notes']/{*}section")})

    def test_the_markup_of_an_fb2_stays(self):
        source = self.folder / "book.fb2"
        source.write_text('<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink"><description><title-info>'
                          '<book-title>衙门</book-title><lang>zh</lang></title-info></description><body><section><title><p>第1章 衙门</p></title>'
                          '<p>他等了一个<strong>时辰</strong>。</p><p>他来到衙门。</p></section></body><body name="notes"><section id="n1"><p>他来到衙门。</p></section></body>'
                          '</FictionBook>', encoding="utf-8")
        self.translate(source, "out.fb2")
        root = etree.parse(self.folder / "out.fb2").getroot()
        strong = root.find(".//{*}strong")
        self.assertEqual((strong.text, strong[0].text, strong[0].tail, strong.tail), ("шичэнь", "[*1]", None, "."))
        self.assertEqual([section.get("id") for section in root.iterfind("{*}body[@name='notes']/{*}section")], ["n1", "ai-note-1", "ai-note-2"])
        self.assertNotIn("\uf8f0", (self.folder / "out.fb2").read_text(encoding="utf-8"))

    def test_the_notes_of_an_epub_stand_on_its_pages(self):
        source = self.folder / "book.epub"
        for version, tag in (("3.0", "aside"), ("2.0", "div")):
            with self.subTest(version):
                with zipfile.ZipFile(source, "w") as archive:
                    archive.writestr("mimetype", "application/epub+zip")
                    archive.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
                                     '<rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
                    archive.writestr("c.opf", f'<package xmlns="http://www.idpf.org/2007/opf" version="{version}"><metadata/><manifest>'
                                     '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/><item id="b" href="b.xhtml" media-type="application/xhtml+xml"/></manifest>'
                                     '<spine><itemref idref="a"/><itemref idref="b"/></spine></package>')
                    for name, text in (("a", "<h1>第1章 衙门</h1><p>他等了一个时辰。</p>"), ("b", "<p>两个时辰后，一个秀才走了十里路。</p><p><a href='a.xhtml'>他来到衙门。</a></p>")):
                        archive.writestr(f"{name}.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>雪</title></head><body>{text}</body></html>')
                self.translate(source, "out.epub", "--state", str(self.folder / f"{version}.sqlite"))
                with zipfile.ZipFile(self.folder / "out.epub") as archive:
                    first, second = (etree.fromstring(archive.read(f"{name}.xhtml")) for name in "ab")
                self.assertEqual(["".join(note.itertext()) for note in first.iterfind(f".//{{*}}{tag}")], ["1 " + WATCH])
                self.assertEqual([note.get("id") for note in second.iterfind(f".//{{*}}{tag}")], ["ai-note-2", "ai-note-3"])
                self.assertIsNone(first.find(".//{*}h1/{*}sup"))

    def test_a_fixed_paragraph_keeps_the_notes(self):
        source = self.text_book()
        self.translate(source, "out.txt")
        self.translate(source, "out.txt", "--fix", "целый шичэнь", "--fix-text", "Прошёл шичэнь.")
        self.assertIn("Прошёл шичэнь.\n* " + WATCH, (self.folder / "out.txt").read_text(encoding="utf-8"))

    def test_the_glossary_explains_words_of_its_own(self):
        source, glossary = self.text_book(), self.folder / "glossary.json"
        plain = {"秀才": {"ru": "сюцай", "strict": False}, "衙门": "ямэнь"}
        glossary.write_text(json.dumps(plain, ensure_ascii=False), encoding="utf-8")
        self.translate(source, "plain.txt", "--glossary", str(glossary))
        plain["秀才"]["footnote"] = "учёный  из бедных."
        glossary.write_text(json.dumps(plain, ensure_ascii=False), encoding="utf-8")
        with patch.object(Backend, "complete", side_effect=AssertionError("Новых запросов быть не должно.")):
            self.translate(source, "own.txt", "--glossary", str(glossary))
        text = (self.folder / "own.txt").read_text(encoding="utf-8")
        self.assertIn("Сюцай — учёный из бедных.", text)
        self.assertEqual(text.count("Сюцай —"), 1)
        self.assertIn(WATCH, text)

    def test_a_word_of_the_glossary_is_found_in_any_case(self):
        for russian, text, end in (("духовный корень", "Нет духовного корня!", 19), ("ци", "Цифры и ци.", 10), ("Небесный Двор", "у Небесного Двора", 17),
                                   ("даньтянь", "в даньтяне", 10), ("ци", "Цифры.", None), ("—", "— Да.", None)):
            with self.subTest(russian, text=text):
                found = Mentions([term_of_user(russian, ["某词"], "нечто.")]).take("某词。", text)
                self.assertEqual([(place, note) for place, _, note, _ in found], [] if end is None else [(end, "нечто")])


class TermTests(TestCase):
    def test_terms_are_told_from_names_and_other_words(self):
        for source, translation, term in (
            ("一刻钟后", "Прошло две кэ", "кэ"), ("三石米", "Три даня риса", "дань"), ("良田百顷", "Сто цинов земли", "цин"), ("他弹琴。", "Он играл на цине.", "цинь"),
            ("师兄！", "— Шисюн!", "шисюн"), ("轻功", "Он владел цингуном", "цингун"), ("他姓秦。", "Это Цинь Мин.", None), ("一担水", "Два ведра воды", None),
            ("一顷刻", "Через минуту", None), ("他弹琴。", "У Циня была цитра", None), ("走了十里", "Десять ли пути", "ли"), ("他在哪里", "Знаешь ли ты, где он?", None),
        ):
            with self.subTest(source, translation=translation):
                self.assertEqual(list(explained([(source, translation)])), [term] if term else [])
