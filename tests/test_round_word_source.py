"""Round 427: a book in a Word document becomes a TXT."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.ebook import Novel, Section
from ai_translator.formats import unsupported_format
from ai_translator.joining import join_folder, joined_name
from ai_translator.webpage import word_lines
from ai_translator.word import write_docx

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class WordSourceTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def word(self, body, name="book.docx"):
        path = self.folder / name
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", f'<w:document xmlns:w="{W}" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><w:body>{body}</w:body></w:document>')
        return path

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["join", *map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def test_only_what_is_printed_is_read(self):
        path = self.word(
            "<w:p><w:pPr><w:pStyle w:val='1'/></w:pPr><w:r><w:t>第一章 </w:t></w:r><w:r><w:t>雪</w:t></w:r></w:p>"
            "<w:p><w:r><w:t xml:space='preserve'>　　他来</w:t></w:r><w:del><w:r><w:delText>去</w:delText></w:r></w:del><w:ins><w:r><w:t>了</w:t></w:r></w:ins><w:r><w:t>。</w:t><w:br/><w:t>天黑了。</w:t></w:r></w:p><w:p/>"
            "<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>隐藏</w:t></w:r><w:r><w:rPr><w:vanish w:val='0'/></w:rPr><w:t>她</w:t></w:r><w:r><w:instrText>PAGE</w:instrText></w:r><w:hyperlink><w:r><w:t>走了。</w:t></w:r></w:hyperlink></w:p>"
            "<mc:AlternateContent><mc:Choice><w:p><w:r><w:t>信</w:t></w:r></w:p></mc:Choice><mc:Fallback><w:p><w:r><w:t>信</w:t></w:r></w:p></mc:Fallback></mc:AlternateContent>")
        self.assertEqual(word_lines(path), ["第一章 雪", "他来了。", "天黑了。", "", "她走了。", "信"])

    def test_a_document_becomes_a_book(self):
        path = self.folder / "雪夜.docx"
        write_docx(Novel("雪夜", "林某", [Section("第一章 雪", 1, ["他来了。"]), Section("第二章 夜", 1, ["她走了。"])], datetime(2026, 1, 2, tzinfo=timezone.utc)), path)
        self.assertIn("Текст взят из файла «雪夜.docx»", self.run_cli(path))
        self.assertEqual(joined_name(path), self.folder / "雪夜.txt")
        self.assertEqual((self.folder / "雪夜.txt").read_text(encoding="utf-8"), "雪夜\n林某\n第一章 雪\n他来了。\n第二章 夜\n她走了。\n")

    def test_a_folder_of_documents(self):
        chapters = self.folder / "book"
        chapters.mkdir()
        for number, text in ((10, "十个人。"), (2, "两个人。")):
            self.word(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>", f"book/{number}.docx")
        self.assertEqual(join_folder(chapters).text, "第2章\n两个人。\n\n第10章\n十个人。\n")

    def test_what_cannot_be_read_is_said(self):
        broken = self.folder / "broken.docx"
        broken.write_bytes(b"PK\x03\x04")
        self.assertIn("повреждён или закрыт паролем", self.run_cli(broken, code=1))
        with zipfile.ZipFile(broken, "w") as archive:
            archive.writestr("a.txt", "")
        self.assertIn("не похож на документ Word", self.run_cli(broken, code=1))
        self.assertIn("документ Word, PDF или книгу Kindle", self.run_cli(self.folder / "none.docx", code=2))
        self.assertIn("ai-translator join", unsupported_format(Path("book.docx")))
