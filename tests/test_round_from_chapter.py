"""Round 416: translate --from-chapter takes the chapters from the middle of a long book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile

import test_round_until_chapter as base
from ai_translator.formats import read_book
from ai_translator.paths import default_output


class FromChapterTests(base.TestCase):
    setUp = base.UntilChapterTests.setUp
    run_cli = base.UntilChapterTests.run_cli
    read = base.UntilChapterTests.read

    def test_a_chapter_in_the_middle_and_then_the_next(self):
        status, text = self.run_cli("--from-chapter", 2, "--until-chapter", 2)
        self.assertEqual(status, 0, text)
        self.assertIn("Берутся главы с 2 по 2 из 3. Первая: 第二章. Последняя: 第二章.", text)
        self.assertIn("Осталось глав: 1. Чтобы читать дальше, повторите команду с --from-chapter 3.", text)
        self.assertEqual(self.backend.asked, ["第二章雨二。雪二。"])
        self.assertEqual(self.read("book.2.ru.txt"), "Глава вторая\n\nСтрока вторая.\nСтрока вторая.\n\n")
        status, text = self.run_cli("--from-chapter", 2, "--until-chapter", 2, command="inspect")
        self.assertIn("Всё уже переведено: новых запросов не будет", text)
        self.assertEqual(self.run_cli("--from-chapter", 3)[0], 0)
        self.assertEqual(self.backend.asked, ["第三章雨三。雪三。"])
        self.assertEqual(self.read("book.3-end.ru.txt"), "Глава третья\n\nСтрока третья.\nСтрока третья.\n\n")

    def test_chapters_that_run_at_once_come_from_the_cache_later(self):
        self.assertEqual(self.run_cli("--parallel", 2, "--from-chapter", 2)[0], 0)
        self.assertEqual(sorted(self.backend.asked), ["第三章雨三。雪三。", "第二章雨二。雪二。"])
        self.assertEqual(self.run_cli("--parallel", 2)[0], 0)
        self.assertEqual(self.backend.asked, ["第一章雨一。雪一。"])
        self.assertTrue(self.read("book.ru.txt").endswith(self.read("book.2-end.ru.txt")))

    def test_the_title_of_the_book_stays(self):
        self.book.write_text("《雪》\n作者：林\n\n" + self.book.read_text(encoding="utf-8"), encoding="utf-8")
        with base.patch.object(base.Backend, "complete", lambda _, model, instructions, data, schema: {
                "translations": [{"id": block["id"], "text": {"《雪》": "«Снег»", "作者：林": "Автор: Линь"}.get(block["text"], "Строка.")}
                                 for block in base.json.loads(data)["blocks"]]}):
            status, text = self.run_cli("--from-chapter", 3, "-o", self.directory / "part.epub")
            self.assertEqual(status, 0, text)
            self.assertEqual(self.run_cli("--from-chapter", 3, "--until-chapter", 3, "--bilingual")[0], 0)
        with zipfile.ZipFile(self.directory / "part.epub") as archive:
            self.assertIn("<dc:title>Снег, главы 2–3</dc:title><dc:creator>Линь</dc:creator>", archive.read("OEBPS/content.opf").decode())
            pages = [name for name in archive.namelist() if "/part" in name]
        # The lines above the first chapter are the first entry of the list.
        self.assertEqual(len(pages), 2)
        self.assertEqual(self.read("book.3.zh-ru.txt"), "«Снег»\n《雪》\nАвтор: Линь\n作者：林\n\nСтрока.\n\nСтрока.\n雨二。\nСтрока.\n雪二。\n\n")

    def test_a_part_is_named_in_a_library(self):
        def title(*arguments):
            self.assertEqual(self.run_cli(*arguments, "--force")[0], 0)
            path = max(self.directory.glob("*.epub"), key=lambda file: file.stat().st_mtime_ns)
            with zipfile.ZipFile(path) as archive:
                text = archive.read("OEBPS/content.opf").decode()
            path.unlink()
            return text[text.index("<dc:title>") + 10:text.index("</dc:title>")]

        here = self.directory
        self.assertEqual(title("--from-chapter", 2, "--until-chapter", 2, "-o", here / "Снег.2.ru.epub"), "Снег, глава 2")
        self.assertEqual(title("--until-chapter", 2, "-o", here / "Снег.epub"), "Снег, главы 1–2")
        self.assertEqual(title("--until-chapter", 3, "-o", here / "Снег.epub"), "Снег")
        self.assertEqual(title("--until-chapter", 2, "--title", "Дождь", "-o", here / "Снег.epub"), "Дождь")
        self.book.write_text("前言。\n\n" + self.book.read_text(encoding="utf-8").replace("第一章", "第十章").replace("第二章", "第十一章").replace("第三章", "第十二章"), encoding="utf-8")
        with base.patch.object(base.Backend, "complete", lambda _, model, instructions, data, schema: {
                "translations": [{"id": block["id"], "text": "Строка."} for block in base.json.loads(data)["blocks"]]}):
            self.assertEqual(title("--from-chapter", 2, "--until-chapter", 3, "-o", here / "Снег.epub"), "Снег, главы 10–11")

    def test_the_other_chapters_of_an_epub_stay_chinese(self):
        source = self.directory / "zh.epub"
        read_book(self.book, with_chapters=True).writer(source, self.book)(source)
        status, text = self.run_cli("--from-chapter", 2, "--until-chapter", 2, book=source)
        self.assertEqual(status, 0, text)
        self.assertNotIn("雨一", "".join(self.backend.asked))
        self.assertNotIn("雨三", "".join(self.backend.asked))
        left = [unit.source for section in read_book(self.directory / "zh.2.ru.epub").sections for unit in section]
        self.assertLessEqual({"雨一。", "雨三。", "第一章", "第三章"}, set(left))
        self.assertNotIn("雨二。", left)

    def test_wrong_choices(self):
        self.assertIn("--from-chapter вне диапазона. Глав с китайским текстом: 3", self.run_cli("--from-chapter", 4)[1])
        self.assertIn("--from-chapter 3 больше, чем --until-chapter 2", self.run_cli("--from-chapter", 3, "--until-chapter", 2)[1])
        self.assertIn("нельзя сочетать с пробой", self.run_cli("--from-chapter", 2, "--for", "sample", command="inspect")[1])
        self.assertIn("Берутся первые главы, 2 из 3", self.run_cli("--from-chapter", 1, "--until-chapter", 2)[1])

    def test_the_names_of_the_files(self):
        for first, until, name in ((1, 1, "1"), (1, 50, "1-50"), (51, 100, "51-100"), (51, 51, "51"), (51, None, "51-end")):
            self.assertEqual(default_output(self.book, "translate", first=first, until=until).name, f"book.{name}.ru.txt")


@base.skipIf(base.QApplication is None, "Нужен Qt для десктопных тестов")
class FromChapterInTheWindowTests(base.TestCase):
    def test_the_field_and_the_next_part(self):
        app = base.QApplication.instance() or base.QApplication([])
        folder = base.Path(self.enterContext(base.TemporaryDirectory())).resolve()
        book = folder / "book.txt"
        book.write_text("第一章\n雨。\n", encoding="utf-8")
        with base.patch("ai_translator.desktop.QSettings", return_value=base.QSettings(str(folder / "desktop.ini"), base.QSettings.Format.IniFormat)):
            window = base.Window()
        try:
            window.source.setText(str(book))
            window.first.setValue(51)
            self.assertEqual(base.Path(window.output.placeholderText()).name, "book.51-end.ru.txt")
            window.until.setValue(60)
            self.assertEqual(base.Path(window.output.placeholderText()).name, "book.51-60.ru.txt")
            arguments = window._arguments("translate", folder / "s.toml", book, folder / "x.txt", [])
            self.assertLessEqual({"--from-chapter=51", "--until-chapter=60"}, set(arguments))
            window._note_chapters({"chapters": 60, "total": 200, "first": 51})
            with base.patch.object(window, "start") as start:
                window._translate_following()
            start.assert_called_once_with("translate")
            self.assertEqual((window.first.value(), window.until.value()), (61, 70))
            window.source.setText(str(folder / "other.txt"))
            self.assertEqual((window.first.value(), window.until.value()), (1, 0))
        finally:
            window.close()
            window.deleteLater()
            base.QCoreApplication.sendPostedEvents(None, base.QEvent.Type.DeferredDelete)
            app.processEvents()
