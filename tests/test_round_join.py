"""Round 184: a folder with a TXT for every chapter becomes one book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.joining import _heading, _order
from ai_translator.mcp_server import ServerError, Translator, client_words


class JoinTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.folder = self.root / "雪夜"
        self.folder.mkdir()

    def write(self, name, text, encoding="utf-8"):
        path = self.folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding=encoding)

    def run_cli(self, *arguments):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = cli(["join", *map(str, arguments)]) or 0
        return code, output.getvalue()

    def test_names_are_put_in_order(self):
        names = ["序章", "0003 雪", "第一章", "第2章 雨", "第九章", "第10章 雪", "第十一章", "第一百零二章", "尾声", "番外2", "番外10", "后记"]
        self.assertEqual(sorted(reversed(names), key=_order), names)
        self.assertEqual([_heading(name) for name in ("0001_第一章 雪", "12. 雪夜", "12", "[003] 第3章", "雪夜", "readme")],
                         ["第一章 雪", "第12章 雪夜", "第12章", "第3章", "雪夜", ""])

    def test_a_book_from_files_and_folders(self):
        for number in (1, 2, 10):
            self.write(f"第{number}章 雪.txt", f"\n他走了{number}步。\n\n")
        self.write("第二卷 山/0011_第十一章 归.txt", "第十一章 归\n天亮了。", "gb18030")
        self.write("第十卷 海/12.txt", "完了。")
        self.write("后记.txt", "谢谢。")
        self.write("readme.txt", "hello")
        self.write(".кеш/第1章.txt", "他")
        code, output = self.run_cli(self.folder)
        self.assertEqual(code, 0, output)
        self.assertIn("после 第2章 сразу 第10章", output)
        self.assertIn("Собрано файлов: 6, от «第1章 雪.txt» до «后记.txt». Без китайского текста, пропущено: 1.", output)
        target = self.root / "雪夜.txt"
        self.assertEqual(target.read_text(encoding="utf-8"),
                         "第1章 雪\n他走了1步。\n\n第2章 雪\n他走了2步。\n\n第10章 雪\n他走了10步。\n\n第二卷 山\n第十一章 归\n天亮了。\n\n"
                         "第十卷 海\n第12章\n完了。\n\n后记\n谢谢。\n")
        self.assertEqual(len(read_book(target, with_chapters=True).chapters), 6)
        code, output = self.run_cli(self.folder)
        self.assertEqual(code, 1)
        self.assertIn("--force", output)
        code, output = self.run_cli(self.folder, "--force", "--json-events")
        events = {event["event"]: event for event in map(json.loads, output.splitlines())}
        self.assertEqual((code, events["output"]["path"], len(events["joined"]["files"])), (0, str(target), 6))

    def test_a_file_of_several_chapters_keeps_its_name(self):
        self.write("1-10.txt", "他走了。")
        self.write("11-20章.txt", "她来了。")
        code, output = self.run_cli(self.folder)
        self.assertEqual(code, 0, output)
        text = self.folder.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("11-20章\n", text)
        self.assertNotIn("第1章", text)

    def test_a_second_copy_of_a_chapter_is_left_out(self):
        self.write("第1章.txt", "他走了很久，天黑了。\n" * 12)
        self.write("第1章(1).txt", "他走了很久，天黑了。\n\n" * 12)
        self.write("第2章.txt", "她来了。")
        self.write("第3章.txt", "她来了。")
        code, output = self.run_cli(self.folder)
        self.assertEqual(code, 0, output)
        self.assertIn("Собрано файлов: 3, от «第1章.txt» до «第3章.txt». Повторяют другой файл, пропущено: 1.", output)

    def test_what_cannot_be_joined_is_named(self):
        self.write("b.txt", "hello")
        for arguments, code, message in (
            ([self.folder], 1, "нет китайского текста"), ([self.root / "нет"], 2, "ждёт папку"),
            ([self.folder, "-o", self.folder / "книга.txt"], 2, "вне папки"), ([self.folder, "-o", self.root / "книга.epub"], 2, ".txt"),
        ):
            with self.subTest(message=message):
                result = self.run_cli(*arguments)
                self.assertEqual(result[0], code, result[1])
                self.assertIn(message, result[1])
        (self.folder / "第1章.txt").write_bytes("他走了，她来了。".encode() * 20 + b"\xff\xfe" + "他走了。".encode())
        code, output = self.run_cli(self.folder)
        self.assertEqual(code, 1)
        self.assertIn("第1章.txt: TXT похож на UTF-8, но повреждён", output)
        output = io.StringIO()
        with redirect_stderr(output):
            self.assertEqual(cli(["inspect", str(self.folder)]), 1)
        self.assertIn("第1章.txt: TXT похож на UTF-8, но повреждён", output.getvalue())


@skipIf(base.QApplication is None, "Нужен Qt для десктопных тестов")
class JoinInTheWindowTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until
    _file_mime = base.DesktopFixTests._file_mime
    _drop = base.DesktopFixTests._drop

    def drop(self, path):
        mime = self._file_mime(path)
        self._drop(self.window, mime)
        self.window.status.setText("")
        self._until(lambda: self.window.status.text())

    def test_a_dropped_folder_becomes_the_book(self):
        folder = self.directory / "глава"
        folder.mkdir()
        self.drop(folder)
        self.assertIn("нет файлов TXT", self.window.status.text())
        (folder / "2.txt").write_text("天亮了。", encoding="utf-8")
        (folder / "1.txt").write_text("他走了。", encoding="utf-8")
        self.drop(folder)
        target = self.directory / "глава.txt"
        self.assertEqual(self.window.source.text(), str(target))
        self.assertIn("файлов 2", self.window.status.text())
        self.assertEqual(target.read_text(encoding="utf-8"), "第1章\n他走了。\n\n第2章\n天亮了。\n")
        # A folder that gets new chapters is dropped again, and nothing is asked.
        with patch("ai_translator.desktop.dialogs._confirm_replace", return_value=False) as asked:
            self.drop(folder)
            self.assertIn("Новых глав нет: файлов 2", self.window.status.text())
            (folder / "3.txt").write_text("他回来了。", encoding="utf-8")
            self.drop(folder)
            self.assertIn("Новые главы добавлены: файлов 3", self.window.status.text())
            self.assertTrue(target.read_text(encoding="utf-8").endswith("第3章\n他回来了。\n"))
            asked.assert_not_called()
            (folder / "1.txt").write_text("她走了。", encoding="utf-8")
            asked.return_value = True
            self.drop(folder)
            asked.assert_called_once()

    def test_a_dropped_folder_of_books_waits_in_turn(self):
        folder = self.directory / "книги"
        folder.mkdir()
        book = "".join(f"第{number}章\n他走了{number}里。\n" for number in range(1, 8))
        for name in ("雪夜.txt", "春江.txt", "三国.txt"):
            (folder / name).write_text(f"{name}\n{book}", encoding="utf-8")
        self.drop(folder)
        self.assertIn("В очереди книг: 2", self.window.status.text())
        self.assertFalse((self.directory / "книги.txt").exists())
        # Volumes of one story have numbers and are joined.
        volumes = self.directory / "тома"
        volumes.mkdir()
        for name in ("雪夜上.txt", "雪夜下.txt"):
            (volumes / name).write_text(f"{name}\n{book}{name}", encoding="utf-8")
        self.drop(volumes)
        self.assertIn("Книга собрана из папки: файлов 2", self.window.status.text())

    def test_the_choice_of_a_book_takes_chapters_too(self):
        page = self.directory / "第1章.html"
        page.write_text("<html><body><p>他走了。</p><p>天黑了。</p></body></html>", encoding="utf-8")
        with zipfile.ZipFile(self.directory / "雪夜.zip", "w") as packed:
            packed.writestr("1.txt", "他走了。")
        other = self.directory / "book.pdf"
        other.write_bytes(b"%PDF")
        target = self.directory / "сборник.txt"
        for chosen, words in ((page, "Книга сохранена в TXT и выбрана: сборник.txt"), (self.directory / "雪夜.zip", "Книга собрана из архива"), (other, "не похож на PDF"), (self.directory / "book.djvu", "DJVU в EPUB")):
            with self.subTest(chosen.name), patch("ai_translator.desktop.QFileDialog.getOpenFileNames", return_value=([str(chosen)], "")), \
                    patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(target), "")):
                self.window._browse_books()
                self.assertIn(words, self.window.status.text())

    def test_a_dropped_archive_becomes_a_book(self):
        archive = self.directory / "雪夜.zip"
        with zipfile.ZipFile(archive, "w") as packed:
            packed.writestr("第2章.txt", "天黑了。")
            packed.writestr("第1章.txt", "他走了。")
        self.drop(archive)
        self.assertIn("Книга собрана из архива: файлов 2", self.window.status.text())
        self.assertEqual(self.window.source.text(), str(self.directory / "雪夜.txt"))

    def test_a_dropped_page_becomes_a_book(self):
        page = self.directory / "page.html"
        page.write_text("<title>第1章 雪_雪夜</title><p>他走了很久。</p><p>天黑了。</p>", encoding="utf-8")
        target = self.directory / "книга.txt"
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(target), "")):
            self.drop(page)
        self.assertEqual(target.read_text(encoding="utf-8"), "第1章 雪\n他走了很久。\n天黑了。\n")
        self.assertEqual(self.window.source.text(), str(target))

    def test_dropped_files_become_one_book_under_the_name_the_user_gives(self):
        files = [self.directory / f"第{number}章.txt" for number in (10, 9)]
        for path in files:
            path.write_text("他走了。", encoding="utf-8")
        (self.directory / "别的书.txt").write_text("别的。", encoding="utf-8")
        mime = self._file_mime(files[0])
        mime.setUrls([base.QUrl.fromLocalFile(str(path)) for path in files])

        def drop(answer):
            with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(answer, "")) as dialog:
                self._drop(self.window, mime)
                self.window.status.setText("")
                self._until(lambda: self.window.status.text())
            dialog.assert_called_once()
            return self.window.status.text()

        chosen = self.window.source.text()
        self.assertIn("Файлы не собраны", drop(""))
        self.assertIn("Не удалось собрать книгу из файлов", drop(str(files[0])))
        self.assertEqual(self.window.source.text(), chosen)
        self.assertEqual(files[0].read_text(encoding="utf-8"), "他走了。")
        self.assertIn("файлов 2 · роман.txt", drop(str(self.directory / "роман")))
        target = self.directory / "роман.txt"
        self.assertEqual(self.window.source.text(), str(target))
        self.assertEqual(target.read_text(encoding="utf-8"), "第9章\n他走了。\n\n第10章\n他走了。\n")


class JoinThroughMcpTests(TestCase):
    def test_an_agent_joins_the_folder(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory).resolve() / "глава"
            folder.mkdir()
            for number in (1, 2, 5):
                (folder / f"{number}.txt").write_text("他走了。", encoding="utf-8")
            translator = Translator()
            result = translator.join_chapters(str(folder))
            self.assertEqual((result["book"], len(result["files"])), (str(folder.with_suffix(".txt")), 3))
            self.assertIn("после 第2章 сразу 第5章", result["warning"])
            with self.assertRaisesRegex(ServerError, "уже существует.*overwrite=true"):
                translator.join_chapters(str(folder))
            with self.assertRaisesRegex(ServerError, "папка.*join_chapters"):
                translator.start_job("translate", str(folder), "codex")
            with self.assertRaisesRegex(ServerError, "не найдена"):
                translator.join_chapters(str(folder / "нет"))
        self.assertIn("join_chapters", client_words("Главы соберёт команда ai-translator join."))
