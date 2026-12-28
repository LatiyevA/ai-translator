"""The window saves the finished part of a book from the cache."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication, _worker


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class PartialBookTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def _choose(self):
        self.window.operation.setCurrentIndex(self.window.operation.findData("partial"))

    def _run(self, events, action="partial"):
        # On macOS Qt decomposes «й» in a process argument, so the text travels as ASCII escapes.
        code = "".join(f"print({json.dumps(event)!r}, flush=True)\n" for event in events)
        with patch("ai_translator.desktop.worker_command", _worker(code)) as command:
            self.window.start(action)
            self._until(lambda: self.window.process is None)
        return command

    def test_only_the_options_that_find_the_cached_answers_are_sent(self):
        self._choose()
        window = self.window
        window.edit.setChecked(True)
        window.retry_kept_drafts.setChecked(True)
        window.proofreading.setChecked(True)
        window.wait_for_limit.setChecked(True)
        window.save_glossary.setText(str(self.directory / "terms.json"))
        window.total_budget_mode.setCurrentIndex(1)
        output = self.directory / "part.txt"
        args = window._arguments("partial", self.directory / "settings.toml", self.source, output, [str(output)])
        self.assertEqual(args[2], "translate")
        self.assertIn("--partial", args)
        self.assertIn("--edit", args)
        self.assertIn(f"--output={output}", args)
        self.assertIn(f"--replace-existing={output}", args)
        for unwanted in ("--proofreading", "--wait-for-limit", "--max-calls", "--max-total-calls", "--retry-kept-drafts"):
            self.assertNotIn(unwanted, args)
        self.assertFalse([value for value in args if value.startswith("--save-glossary")])
        self.assertEqual(window.output.placeholderText(), str(self.source.with_suffix(".part.ru.txt")))
        self.assertFalse(window.proofreading.isEnabled() or window.save_glossary.isEnabled()
                         or window.retry_kept_drafts.isEnabled())

    def test_the_estimate_is_the_one_of_the_translation(self):
        self._choose()
        args = self.window._arguments("inspect", self.directory / "settings.toml", self.source, None, [])
        self.assertEqual(args[args.index("--for") + 1], "translate")

    def test_the_result_opens_and_the_last_translation_stays_restorable(self):
        self._choose()
        output = self.source.with_suffix(".part.ru.txt")
        before = self.window.preferences.value("lastRun")
        message = "Готовых пакетов: 3 из 8. Остальной текст оставлен на китайском."
        self._run([{"event": "partial", "message": message, "finished": 3, "batches": 8},
                   {"event": "output", "path": str(output), "role": "result", "message": str(output)}])
        summary = self.window.run_summary.toPlainText()
        self.assertIn("Сохранить готовую часть", summary)
        self.assertIn(message, summary)
        self.assertIn(str(output), summary)
        self.assertTrue(self.window.open_result.isEnabled())
        self.assertEqual(self.window.preferences.value("lastRun"), before)
        self.assertEqual(self.window._history(), [])

    def test_a_run_stopped_by_an_error_points_at_its_finished_part(self):
        for finished in (0, 4):
            with self.subTest(finished=finished):
                error = {"event": "error", "message": "x", **({"finished": finished} if finished else {})}
                code = f"print({json.dumps(error)!r}, flush=True)\nraise SystemExit(1)\n"
                with patch("ai_translator.desktop.worker_command", _worker(code)):
                    self.window.start("translate")
                    self._until(lambda: self.window.process is None)
                self.assertEqual("«Сохранить готовую часть»" in self.window.status.text(), bool(finished))

    def _run_chapters(self, chapters, total=120):
        name = self.window.output.placeholderText()
        return self._run([{"event": "chapters_taken", "message": f"Берутся первые главы, {chapters} из {total}.", "chapters": chapters, "total": total},
                          {"event": "output", "path": name, "role": "result", "message": name}], "translate")

    def test_the_following_chapters_of_a_long_book(self):
        window = self.window
        self.assertTrue(window.following.isHidden())
        window.until.setValue(50)
        self._run_chapters(50)
        self.assertEqual((window.following.isHidden(), window.following.text()), (False, "Перевести ещё глав: 50"))
        self.assertIn("50 из 120", window.run_summary.toPlainText())
        # The offer belongs to this book and to the number of chapters that is ready.
        window.until.setValue(60)
        self.assertTrue(window.following.isHidden())
        window.until.setValue(50)
        self.assertFalse(window.following.isHidden())
        with patch.object(window, "start") as start:
            window.following.click()
        start.assert_called_once_with("translate")
        self.assertEqual(window.until.value(), 100)
        self._run_chapters(100)
        self.assertEqual(window.following.text(), "Перевести остальное")
        with patch.object(window, "start"):
            window.following.click()
        self.assertEqual(window.until.value(), 0)
        output = window.output.placeholderText()
        self._run([{"event": "output", "path": output, "role": "result", "message": output}], "translate")
        self.assertTrue(window.following.isHidden())

    def test_the_report_on_a_sample_only_informs(self):
        header = {"event": "proofreading", "message": "Вычитка: замечаний 1.", "parts": 1, "checked": 0, "source": "book.txt", "revision": "r", "findings": 1,
                  "doubts": 1, "kinds": {"unverified": 1}, "path": "x"}
        row = {"event": "proofreading_item", "revision": "r", "section": 1, "block": 1, "part": 1, "stage": "translate", "status": "unverified", "attention": True,
               "reason": "Проверьте.", "remark": "Проверь.", "original_excerpt": "他走了。", "message": "1/1/1 · перевод · Проверьте. · 他走了。"}
        for action, fixable in (("sample", False), ("translate", True)):
            with self.subTest(action):
                self._run([{"event": "output", "path": str(self.directory / "x.txt"), "role": "result", "message": "x"}, header, row], action)
                view = self.window.review_summary
                self.assertEqual(len(view.items.doubts), 1, self.window.log.toPlainText())
                self.assertEqual([button.isEnabled() for button in (view.fix, view.read, view.fix_all)], [fixable] * 3)
                self.assertEqual(self.window.results.currentWidget() is view, fixable)

    def test_nothing_ready_is_not_called_a_book_without_chinese(self):
        self._choose()
        message = "В кеше нет готовых пакетов для этих параметров запуска. Выходной файл не создан."
        self._run([{"event": "notice", "message": message, "outputs": []}])
        self.assertEqual(self.window.status.text(), "Готовой части пока нет.")
        self.assertIn(message, self.window.run_summary.toPlainText())

    def test_the_real_worker_reads_the_command(self):
        self._choose()
        self.window.start("partial")
        self._until(lambda: self.window.process is None, timeout=30)
        self.assertEqual(self.window.status.text(), "Готовой части пока нет.")
        self.assertFalse(self.source.with_suffix(".part.ru.txt").exists())

    def test_a_stopped_translation_points_to_the_finished_part(self):
        code = ("print(json.dumps({'event': 'progress', 'message': 'Перевод 2/9', 'stage': 'Перевод', "
                "'current': 2, 'total': 9}), flush=True)\ntime.sleep(60)\n")
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            self.window.start("translate")
            self._until(lambda: self.window.last_progress is not None)
            self.window.cancel()
            self._until(lambda: self.window.process is None, timeout=20)
        self.assertIn("«Сохранить готовую часть»", self.window.status.text())


if __name__ == "__main__":
    from unittest import main
    main()
