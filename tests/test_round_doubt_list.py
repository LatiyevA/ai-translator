"""Round 196: the doubtful places of the proofreading report become a list for --fix-file."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import lxml.html

import test_fixes_desktop as base
from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.fixes import read_wishes, write_doubts
from ai_translator.provider import Usage

if base.QApplication is not None:
    from PySide6.QtCore import Qt

LINES = {"李梅走了。": "Ли Мэй ушла.", "李梅笑了。": "Ли Мэй улыбнулась.", "李梅坐下了。": "Ли Мэй села.", "李梅哭了。": "Ли Мэй заплакала.",
         "李梅想了很久，她为什么还不回来？": "Ли Мэй долго думал о ней.", "天亮了。": "Рассвело."}


class DoubtListTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.book = self.directory / "book.txt"
        self.book.write_text("\n".join(LINES), encoding="utf-8")
        self.terms = self.directory / "terms.json"
        self.terms.write_text('{"李梅": "Ли Мэй"}', encoding="utf-8")
        self.asked = []

    def run_cli(self, *arguments):
        asked = self.asked

        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                payload = json.loads(data)
                if "remark" in payload:
                    asked.append(payload["remark"])
                    return {"translations": [{"id": 1, "text": "Ли Мэй долго думала: почему она не возвращается?"}]}
                return {"translations": [{"id": block["id"], "text": LINES[block["text"]]} for block in payload["blocks"]]}

        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            code = cli(["translate", "--no-auto-glossary", "--glossary", str(self.terms), "--force", *arguments, str(self.book)]) or 0
        return code, output.getvalue()

    def test_the_list_may_hold_one_kind(self):
        doubts = self.directory / "doubts.txt"
        code, output = self.run_cli("--proofreading", "--save-doubts", str(doubts), "--doubts-of", "speech_lost, number_changed")
        self.assertEqual(code, 0, output)
        self.assertIn("вопроса нет", doubts.read_text(encoding="utf-8"))
        self.assertNotIn("в мужском роде", doubts.read_text(encoding="utf-8"))
        doubts.unlink()
        self.assertIn("среди этих видов не нашлось", self.run_cli("--proofreading", "--save-doubts", str(doubts), "--doubts-of", "latin_left")[1])
        self.assertFalse(doubts.exists())
        with self.assertRaises(SystemExit):
            self.run_cli("--doubts-of", "speech")

    def test_the_list_goes_straight_into_the_fix(self):
        doubts = self.directory / "doubts.txt"
        code, output = self.run_cli("--proofreading", "--save-doubts", str(doubts))
        self.assertEqual((code, output.count(str(doubts))), (0, 1), output)
        self.assertIn("стоит проверить 2 (речь и вопросы 1, род героя 1)", output)
        wish, = read_wishes(doubts)
        self.assertEqual(wish.phrase, "李梅想了很久，她为什么还不回来？")
        self.assertEqual(wish.remark, "Оригинал заканчивается вопросом, а в переводе вопроса нет. Ли Мэй — женщина.")
        self.assertIn("# 1/5/1 · О персонаже «Ли Мэй»", doubts.read_text(encoding="utf-8"))
        self.assertIn("\n# Ли Мэй долго думал о ней.\n", doubts.read_text(encoding="utf-8"))
        code, output = self.run_cli("--fix-file", str(doubts))
        self.assertEqual((code, self.asked), (0, [wish.remark]), output)
        self.assertIn("Ли Мэй долго думала: почему", (self.directory / "book.ru.txt").read_text(encoding="utf-8"))
        # The next report is about the book as it is now, so the list does not come back.
        doubts.unlink()
        code, output = self.run_cli("--proofreading", "--save-doubts", str(doubts))
        self.assertEqual((code, doubts.exists()), (0, False), output)

    def test_the_list_may_be_a_page(self):
        page = self.directory / "места.html"
        code, output = self.run_cli("--proofreading", "--save-doubts", str(page))
        self.assertEqual(code, 0, output)
        places = lxml.html.fromstring(page.read_bytes()).findall(".//article")
        self.assertEqual([place.get("data-of") for place in places], ["speech_lost", "gender_changes"])
        self.assertEqual({place.get("data-phrase") for place in places}, {"李梅想了很久，她为什么还不回来？"})
        self.assertEqual([place.get("data-remark") for place in places], ["Оригинал заканчивается вопросом, а в переводе вопроса нет.", "Ли Мэй — женщина."])
        self.assertIn('id="save"', page.read_text(encoding="utf-8"))

    def test_a_list_goes_on_where_a_spent_limit_stopped_it(self):
        self.assertEqual(self.run_cli()[0], 0)
        wishes = self.directory / "list.txt"
        wishes.write_text("李梅走了。 => Точнее.\n李梅笑了。\n", encoding="utf-8")
        code, output = self.run_cli("--fix-file", str(wishes), "--max-calls", "1")
        self.assertEqual((code != 0, self.asked), (True, ["Точнее."]), output)
        code, output = self.run_cli("--fix-file", str(wishes))
        self.assertEqual((code, self.asked), (0, ["Точнее.", ""]), output)
        self.assertIn("Этот абзац уже исправлен по этому замечанию", output)
        wishes.write_text("李梅走了。 => Живее.\n李梅笑了。\n", encoding="utf-8")
        self.assertEqual(self.run_cli("--fix-file", str(wishes))[0], 0)
        # A single paragraph is always asked for: the reader wants another try.
        self.assertEqual(self.run_cli("--fix", "李梅走了。", "--remark", "Живее.")[0], 0)
        self.assertEqual(self.asked, ["Точнее.", "", "Живее.", "Живее."])
        self.assertEqual(self.run_cli("--unfix", "李梅笑了。")[0], 0)
        self.assertEqual(self.run_cli("--fix-file", str(wishes))[0], 0)
        self.assertEqual(self.asked[4:], [""])

    def test_a_separator_inside_the_original_does_not_cut_the_phrase(self):
        line = "李梅 · 王五 · 你们去吗？"
        self.book.write_text(line, encoding="utf-8")
        with patch.dict(LINES, {line: "Ли Мэй, Ван У, вы пойдёте."}):
            row = json.loads(self.run_cli("--proofreading", "--json-events")[1].strip().splitlines()[-1])
            phrase = row["message"].rpartition(" · ")[2]
            code, output = self.run_cli("--fix", phrase, "--remark", "Это вопрос.")
        self.assertEqual((phrase, code, self.asked), ("李梅·王五·你们去吗？", 0, ["Это вопрос."]), output)

    def test_the_terminal_shows_a_row_on_several_lines(self):
        output = self.run_cli("--proofreading")[1]
        self.assertIn("\n\n1/5/1 · перевод\n    Оригинал заканчивается вопросом, а в переводе вопроса нет.\n    Ли Мэй долго думал о ней.\n"
                      "    李梅想了很久，她为什么还不回来？\n", output)

    def test_without_doubts_there_is_no_file(self):
        self.book.write_text("天亮了。", encoding="utf-8")
        doubts = self.directory / "doubts.txt"
        code, output = self.run_cli("--proofreading", "--save-doubts", str(doubts))
        self.assertEqual((code, doubts.exists()), (0, False), output)
        self.assertIn("Мест, которые стоит проверить, не нашлось", output)

    def test_the_option_needs_the_report_and_a_text_file(self):
        self.assertIn("--doubts-of выбирает места для списка", self.run_cli("--proofreading", "--doubts-of", "speech_lost")[1])
        self.assertIn("--save-doubts применяется вместе с --proofreading", self.run_cli("--save-doubts", "x.txt")[1])
        self.assertIn("с расширением .txt или .html", self.run_cli("--proofreading", "--save-doubts", "x.json")[1])

    def test_marks_of_the_list_inside_the_original_do_not_break_the_line(self):
        path = self.directory / "list.txt"
        write_doubts(path, [("1/1/1", "# 甲=>乙:=丙", "Точнее.\nЖивее."), ("1/1/1", "# 甲=>乙:=丙", "Точнее. Живее.")])
        wish, = read_wishes(path)
        self.assertEqual((wish.phrase.split(), wish.remark, wish.text), (["甲", "乙", "丙"], "Точнее. Живее.", None))


@skipIf(base.QApplication is None, "Нужен Qt для десктопных тестов")
class DoubtsInTheWindowTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def report(self, *mendable):
        from ai_translator.desktop_panels import ProofreadingRows
        rows = ProofreadingRows()
        for doubt in mendable:
            rows.append(f"1/1/1 · {doubt.reason} · {doubt.original}", doubt=True, mendable=doubt)
        rows.append("1/2/1 · Глава 1 · Редактура · изменено · 他走了。")
        self.window.review_summary.set_report({"message": "", "parts": 1, "checked": 1, "source": "", "revision": ""}, rows)
        return self.window.review_summary

    def test_the_marked_places_are_translated_again(self):
        from ai_translator.desktop_dialogs import DoubtsDialog
        from ai_translator.desktop_panels import Doubt
        window = self.window
        view = self.report(Doubt("Глава 1", "Имя.", "Чжань Вэй ушёл", "张伟走了。", "Имя пишется «Чжан Вэй».", True),
                           Doubt("Глава 1", "Короткий.", "Да", "天亮了。", "Переведи всё.", False),
                           Doubt("", "Род.", "Ли Мэй ушёл", "张伟走了。", "Ли Мэй — женщина.", True))
        seen = []

        def use(dialog):
            seen.append((dialog.fix.text(), [row[1] for row in dialog.chosen()]))
            dialog.all.click()
            seen.append(dialog.fix.text())
            dialog.table.item(1, 3).setText("Точнее.")
            dialog._box(2).setCheckState(Qt.CheckState.Unchecked)
            seen.append(dialog.all.isChecked())
            dialog.fix.click()
            return dialog.result()

        with patch.object(DoubtsDialog, "exec", use), patch.object(window, "start") as start:
            view.fix_all.click()
        start.assert_called_once_with("fix")
        self.assertEqual(seen, [("Перевести заново (1)", ["张伟走了。", "张伟走了。"]), "Перевести заново (2)", False])
        saved = Path(window.fix_file.text())
        self.assertEqual([(wish.phrase, wish.remark) for wish in read_wishes(saved)],
                         [("张伟走了。", "Имя пишется «Чжан Вэй»."), ("天亮了。", "Точнее.")])
        self.assertIn("# Глава 1 · Имя.\n# Чжань Вэй ушёл\n", saved.read_text(encoding="utf-8"))
        with patch.object(DoubtsDialog, "exec", lambda dialog: (dialog._mark_all(False), dialog.reject(), dialog.result())[2]), \
                patch.object(window, "start") as start:
            view.fix_all.click()
        start.assert_not_called()

    def test_a_place_that_is_right_does_not_come_back(self):
        from ai_translator.desktop_dialogs import DoubtsDialog
        window = self.window
        def row(block, translated):
            return {"event": "proofreading_item", "message": f"1/{block}/1 · Имя. · 张伟走了。", "reason": "Имя.", "remark": "Точнее.",
                    "original_excerpt": "张伟走了。", "translation_excerpt": translated, "status": "name_misspelled", "sure": True, "attention": True}
        header = {"event": "proofreading", "message": "Вычитка: 2.", "parts": 2, "checked": 0, "source": "x", "revision": "r", "doubts": 2}

        def run(*rows):
            code = "".join(f"print({json.dumps(event)!r}, flush=True)\n" for event in (header, *rows))
            with patch("ai_translator.desktop.worker_command", base._worker(code)), patch("ai_translator.desktop_dialogs._confirm_replace", return_value=True):
                window.start("translate")
                self._until(lambda: window.process is None)

        window.source.setText(str(self.source))
        run(row(1, "Чжань"), row(2, "Чжен"))
        view = window.review_summary
        self.assertIs(window.results.currentWidget(), view)

        def settle(dialog):
            dialog._box(1).setCheckState(Qt.CheckState.Unchecked)
            dialog.right.click()
            return dialog.result()

        with patch.object(DoubtsDialog, "exec", settle), patch.object(window, "start") as start:
            view.fix_all.click()
        start.assert_not_called()
        self.assertEqual([row.text for row in view.shown], ["1/2/1 · Имя. · 张伟走了。"])
        run(row(1, "Чжань"))
        self.assertFalse(view.fix_all.isEnabled())
        self.assertIs(window.results.currentWidget(), window.run_summary)
        self.assertIn("уже отметили как верные: 1.", window.run_summary.toPlainText())
        self.assertEqual([row.text for row in view.shown], ["1/1/1 · Имя. · 张伟走了。"])
        run(row(1, "Чжэнь"))
        self.assertTrue(view.fix_all.isEnabled())

    def test_the_list_goes_after_its_run_and_stays_after_a_stop(self):
        from ai_translator.desktop_dialogs import DoubtsDialog
        from ai_translator.desktop_panels import Doubt
        window = self.window
        view = self.report(Doubt("Глава 1", "Имя.", "Чжань Вэй ушёл", "张伟走了。", "Точнее.", True))
        press = lambda dialog: (dialog.fix.click(), dialog.result())[1]  # noqa: E731
        for code, listed, action in (("sys.exit(1)", True, "fix"), ("print()", False, "translate")):
            with self.subTest(code=code), patch.object(DoubtsDialog, "exec", press), \
                    patch("ai_translator.desktop.worker_command", base._worker(code)):
                view.fix_all.click()
                self._until(lambda: window.process is None)
            self.assertEqual((bool(window.fix_file.text()), window.operation.currentData()), (listed, action))

    def test_the_list_can_be_kept_for_later(self):
        from ai_translator.desktop_dialogs import DoubtsDialog
        from ai_translator.desktop_panels import Doubt
        window = self.window
        view = self.report(Doubt("Глава 1", "Имя.", "Чжань Вэй ушёл", "张伟走了。", "Точнее.", True))
        window.fix_phrase.setText("старая фраза")
        target = self.directory / "места"
        with patch.object(DoubtsDialog, "exec", lambda dialog: (dialog.save.click(), dialog.result())[1]), patch.object(window, "start") as start:
            with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=("", "")):
                view.fix_all.click()
            self.assertEqual(window.fix_file.text(), "")
            with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(target), "")):
                view.fix_all.click()
        start.assert_not_called()
        saved = target.with_suffix(".txt")
        self.assertEqual((window.operation.currentData(), window.fix_file.text(), window.fix_phrase.text()), ("fix", str(saved), ""))
        self.assertEqual([(wish.phrase, wish.remark) for wish in read_wishes(saved)], [("张伟走了。", "Точнее.")])
        view.set_report(None, None)
        self.assertFalse(view.fix_all.isEnabled())

    def test_only_rows_with_a_remark_can_be_mended(self):
        from ai_translator.desktop import _mendable
        event = {"reason": "Имя.", "original_excerpt": "他", "status": "name_misspelled", "sure": True, "chapter_title": "第1章", "chapter_translation": "Глава 1"}
        self.assertIsNone(_mendable(event))
        doubt = _mendable({**event, "remark": "Точнее."})
        self.assertEqual((doubt.place, doubt.translated, doubt.sure), ("Глава 1", "", True))
        self.assertFalse(_mendable({**event, "remark": "Точнее.", "status": "length_unusual", "sure": False}).sure)
