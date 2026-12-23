"""Round 196: the doubtful places of the proofreading report become a list for --fix-file."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.fixes import read_wishes, write_doubts
from ai_translator.provider import Usage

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

    def test_the_list_goes_straight_into_the_fix(self):
        doubts = self.directory / "doubts.txt"
        code, output = self.run_cli("--proofreading", "--save-doubts", str(doubts))
        self.assertEqual((code, output.count(str(doubts))), (0, 1), output)
        self.assertIn("стоит проверить 2 (сверить с оригиналом 1, род героя 1)", output)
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
            row = self.run_cli("--proofreading")[1].strip().splitlines()[-1]
            phrase = row.rpartition(" · ")[2]
            code, output = self.run_cli("--fix", phrase, "--remark", "Это вопрос.")
        self.assertEqual((phrase, code, self.asked), ("李梅·王五·你们去吗？", 0, ["Это вопрос."]), output)

    def test_without_doubts_there_is_no_file(self):
        self.book.write_text("天亮了。", encoding="utf-8")
        doubts = self.directory / "doubts.txt"
        code, output = self.run_cli("--proofreading", "--save-doubts", str(doubts))
        self.assertEqual((code, doubts.exists()), (0, False), output)
        self.assertIn("Мест, которые стоит проверить, не нашлось", output)

    def test_the_option_needs_the_report_and_a_text_file(self):
        self.assertIn("--save-doubts применяется вместе с --proofreading", self.run_cli("--save-doubts", "x.txt")[1])
        self.assertIn("с расширением .txt", self.run_cli("--proofreading", "--save-doubts", "x.json")[1])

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

    def test_the_list_is_saved_and_chosen_for_the_fix(self):
        from ai_translator.desktop_panels import ProofreadingRows
        window, rows = self.window, ProofreadingRows()
        view = window.review_summary
        rows.append("1/1/1 · Глава 1 · Перевод · Причина. · 天亮了。", doubt=True, remark="Точнее.")
        rows.append("1/2/1 · Глава 1 · Редактура · изменено · 他走了。")
        window.fix_phrase.setText("старая фраза")
        view.set_report({"message": "", "parts": 1, "checked": 1, "source": "", "revision": ""}, rows)
        target = self.directory / "места"
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=("", "")):
            view.fix_all.click()
        self.assertEqual(window.fix_file.text(), "")
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(target), "")):
            view.fix_all.click()
        saved = target.with_suffix(".txt")
        self.assertEqual((window.operation.currentData(), window.fix_file.text(), window.fix_phrase.text()), ("fix", str(saved), ""))
        self.assertEqual([(wish.phrase, wish.remark) for wish in read_wishes(saved)], [("天亮了。", "Точнее.")])
        self.assertIn("# 1/1/1 · Глава 1 · Перевод · Причина.", saved.read_text(encoding="utf-8"))
        view.set_report(None, None)
        self.assertFalse(view.fix_all.isEnabled())
