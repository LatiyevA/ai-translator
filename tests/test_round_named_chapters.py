"""Chapters that have a name and no number are chapters all the same, when the document says so."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.alone import OwnCheck
from ai_translator.checking import Check
from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.joining import join_folder
from ai_translator.provider import Usage
from ai_translator.txt_structure import txt_auto_titles
from ai_translator.uniting import read_novel
from ai_translator.webpage import every_line, story_lines

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
TITLES = {"雪夜奇谭": "Снежные истории", "初雪": "Первый снег", "归人": "Вернувшийся", "春天": "Весна"}
TEXT = "他走了很远的路，天黑了才停下来休息。"
MARKDOWN = "# 雪夜奇谭\n" + "".join(f"\n## {title}\n\n{TEXT}\n\n雪停了。\n" for title in list(TITLES)[1:])


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        def russian(text):
            sign, _, title = text.rpartition(" ")
            return f"{sign} {TITLES[title]}".strip() if title in TITLES else "Он прошёл долгий путь и остановился отдохнуть, лишь когда стемнело." if len(text) > 8 else "Снег перестал."
        return {"entries": []} if "entries" in schema["properties"] else {
            "translations": [{"id": block["id"], "text": russian(block["text"])} for block in json.loads(data)["blocks"]]}


class NamedChaptersTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def test_every_document(self):
        for name, text in (("a.md", MARKDOWN), ("b.md", MARKDOWN.replace("# 雪夜奇谭\n", "雪夜奇谭\n====\n").replace("## 初雪\n", "初雪\n---\n"))):
            with self.subTest(name):
                (self.folder / name).write_text(text, encoding="utf-8")
                self.assertEqual([line for line in story_lines(self.folder / name) if "#" in line], ["# 雪夜奇谭", "## 初雪", "## 归人", "## 春天"])
                self.assertEqual([line for line in every_line(self.folder / name) if line][:2], ["雪夜奇谭", "初雪"])
        page = "<html><body><div>{}</div></body></html>".format("".join(f"<h2>{title}</h2><p>{TEXT}</p><p>雪停了。</p>" for title in list(TITLES)[1:]))
        (self.folder / "a.html").write_text(page, encoding="utf-8")
        self.assertEqual([line for line in story_lines(self.folder / "a.html") if "#" in line], ["## 初雪", "## 归人", "## 春天"])
        look = '<w:style w:styleId="{}"><w:name w:val="{}"/>{}</w:style>'
        styles = look.format("A", "heading 2", "") + look.format("B", "Глава", '<w:pPr><w:outlineLvl w:val="1"/></w:pPr>') + look.format("C", "x", '<w:basedOn w:val="B"/>')
        body = "".join(f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{title}</w:t></w:r></w:p><w:p><w:r><w:t>{TEXT}</w:t></w:r></w:p>' for style, title in zip("ABC", list(TITLES)[1:]))
        with zipfile.ZipFile(self.folder / "a.docx", "w") as archive:
            archive.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
            archive.writestr("word/styles.xml", f"<w:styles {W}>{styles}</w:styles>")
        self.assertEqual([line for line in story_lines(self.folder / "a.docx") if "#" in line], ["## 初雪", "## 归人", "## 春天"])

    def test_rtf(self):
        def hans(text):
            return "".join(f"\\u{ord(character)}?" for character in text)

        body = "".join(f"\\pard\\outlinelevel1 {{\\b {hans(title)}}}\\par\\pard {hans(TEXT)}{{\\footnote {hans('注')}}}\\par\\line {hans('雪停了。')}\\par\n" for title in list(TITLES)[1:])
        styles = "{\\stylesheet{\\s0\\ql Normal;}{\\s22\\outl{\\*\\x 1}\\b heading 2;}{\\s3 x;}}"
        for text in (body, styles + body.replace("\\outlinelevel1", "\\plain\\s22\\ql")):
            (self.folder / "a.rtf").write_text("{\\rtf1\\ansi " + text + "}", encoding="ascii")
            self.assertEqual([line for line in story_lines(self.folder / "a.rtf") if line],
                             [line for title in list(TITLES)[1:] for line in (f"## {title}", TEXT, "（注：注）", "雪停了。")])

    def test_numbered_chapters_need_no_sign(self):
        (self.folder / "a.md").write_text(f"# 雪夜奇谭\n\n## 第一章 初雪\n\n{TEXT}\n\n## 第二章 归人\n\n{TEXT}\n", encoding="utf-8")
        self.assertFalse(any("#" in line for line in story_lines(self.folder / "a.md")))

    def test_a_folder_of_chapters_with_names(self):
        folder = self.folder / "雪"
        folder.mkdir()
        for name in list(TITLES)[1:]:
            (folder / f"{name}.txt").write_text(f"{name}\n{TEXT}\n", encoding="utf-8")
        joined = join_folder(folder)
        titles = [path.stem for path in joined.files]
        self.assertEqual(joined.text, "\n".join(f"# {title}\n{TEXT}\n" for title in titles))
        # A book joined before the signs were written only gets its new chapters.
        old = self.folder / "雪.txt"
        # Notepad saves the ends of the lines and the beginning of the file in its own way.
        for encoding, ends in (("utf-8", "\n"), ("utf-8-sig", "\r\n")):
            old.write_text("\n".join(f"{title}\n{TEXT}\n" for title in titles[:2]), encoding=encoding, newline=ends)
            self.assertEqual(joined.like(old).growth(old), f"\n\n{titles[2]}\n{TEXT}\n")
        for text in (joined.text, "Другое"):
            old.write_text(text, encoding="utf-8")
            self.assertEqual(joined.like(old), joined)
        # A volume with chapters of its own keeps its name as it is.
        (folder / f"{titles[0]}.txt").write_text(f"第一章 雪\n{TEXT}\n" * 6 + f"第二章 风\n{TEXT}\n", encoding="utf-8")
        self.assertFalse(join_folder(folder).text.startswith("#"))

    def test_what_is_a_heading_of_a_txt(self):
        lines = MARKDOWN.split("\n")
        self.assertEqual(list(txt_auto_titles(lines).values()), list(TITLES))
        self.assertEqual(txt_auto_titles(["# 初雪", TEXT]), {})
        self.assertEqual(txt_auto_titles(["#初雪", "#归人", "# # #", "# Chapter", "# x", TEXT]), {})

    def test_the_check_pairs_them_by_their_order(self):
        zh, ru = self.folder / "a.txt", self.folder / "a.ru.txt"
        zh.write_text(MARKDOWN, encoding="utf-8")
        lines = [f"{line.rpartition(' ')[0]} {TITLES[title]}".strip() if (title := line.rpartition(" ")[2]) in TITLES else "Он прошёл долгий путь и остановился отдохнуть, лишь когда стемнело." if line == TEXT
                 else "Снег перестал." if line else "" for line in MARKDOWN.split("\n")]
        # The second chapter has lost most of its text, which must not move the third one.
        lines[lines.index("## Вернувшийся") + 2] = "Он пришёл."
        ru.write_text("\n".join(lines), encoding="utf-8")
        check = Check(zh, ru)
        self.assertEqual([(pair.source, pair.translation) for pair in check.pairs if pair.opens], list(TITLES.items()))
        self.assertEqual({pair.chapter for pair in check.pairs}, set(TITLES.values()))
        markdown = self.folder / "b.md"
        markdown.write_text("\n".join(lines), encoding="utf-8")
        self.assertEqual(len([pair for pair in Check(zh, markdown).pairs if pair.opens]), 4)
        # And the translation alone becomes a book with its chapters.
        for path in (ru, markdown):
            book = read_novel(path, datetime(2026, 1, 1, tzinfo=timezone.utc))
            self.assertEqual([(section.level, section.title) for section in book.sections], [(1, "Снежные истории"), (2, "Первый снег"), (2, "Вернувшийся"), (2, "Весна")])
        self.assertEqual([pair.chapter for pair in OwnCheck(ru).pairs if pair.opens], list(TITLES.values()))
        # With another number of headings the paragraphs alone tell.
        ru.write_text("\n".join(lines) + "\n## От переводчика\n\nСпасибо всем, кто читал эту повесть.\n", encoding="utf-8")
        self.assertEqual(Check(zh, ru).pairs[1].translation, "Первый снег")

    def test_a_model_that_leaves_the_sign_out(self):
        book = self.folder / "雪.txt"
        book.write_text(MARKDOWN, encoding="utf-8")
        found = read_book(book, None, with_chapters=True)
        for unit in found.sections[0]:
            unit.replace(TITLES.get(unit.source.rpartition(" ")[2], "Снег."))
        found.write(self.folder / "a.ru.txt")
        text = (self.folder / "a.ru.txt").read_text(encoding="utf-8")
        self.assertIn("# Снежные истории\n", text)
        self.assertIn("\n## Весна\n", text)

    def test_the_book_has_its_contents(self):
        book = self.folder / "雪.txt"
        book.write_text(MARKDOWN, encoding="utf-8")
        self.assertEqual([chapter.title for chapter in read_book(book, None, with_chapters=True).chapters], list(TITLES))
        output, target = io.StringIO(), self.folder / "снег.epub"
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(book), "-o", str(target)]) or 0, 0, output.getvalue())
            self.assertEqual(cli(["translate", str(book)]) or 0, 0, output.getvalue())
        with zipfile.ZipFile(target) as archive:
            pages = "".join(archive.read(name).decode() for name in archive.namelist() if "part" in name)
        self.assertIn("<h1>Снежные истории</h1>", pages)
        self.assertIn("<h2>Первый снег</h2>", pages)
        self.assertNotIn("#", pages)
        self.assertIn("## Первый снег", (self.folder / "雪.ru.txt").read_text(encoding="utf-8"))
