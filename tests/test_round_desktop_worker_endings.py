"""How the window reports a worker that crashed, stopped early or named its command-line options."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import sqlite3
from contextlib import closing
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication, _worker

from ai_translator.pipeline import BudgetExceeded, Requests, default_state_path, read_request_budget

if QApplication is not None:
    pass


def event(kind: str, message: str, **fields) -> str:
    import json
    return f"print({json.dumps(json.dumps({'event': kind, 'message': message, **fields}, ensure_ascii=False))}, flush=True)\n"


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class DesktopWorkerEndingTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until
    _run_fake = base.DesktopFixTests._run_fake

    def test_command_line_options_are_named_as_window_fields(self):
        cases = (
            (event("budget", "Достигнут лимит запросов на один запуск. Запустите снова, чтобы продолжить с места "
                             "остановки.", option="--max-calls"),
             "Лимит задаётся в поле «Лимит запросов на запуск»."),
            (event("budget", "Исчерпан общий лимит запросов: 3/3.", option="--max-total-calls"),
             "Лимит задаётся в поле «Общий лимит запросов»."),
            (event("error", "Ошибка: --start-batch вне диапазона. Пакетов: 1."),
             "Ошибка: «Первый пакет пробы» вне диапазона. Пакетов: 1."),
            (event("error", "Ошибка: Укажите кодировку параметром --encoding, например --encoding=big5hkscs."),
             "Ошибка: Укажите кодировку в поле «Кодировка TXT», например big5hkscs."),
        )
        for code, expected in cases:
            with self.subTest(expected=expected):
                self._run_fake(code + "sys.exit(1)")
                self.assertIn(expected, self.window.status.text())
                self.assertNotIn("--", self.window.status.text())

    @skipIf(os.name != "posix", "Сигналы есть только в POSIX")
    def test_a_worker_killed_by_a_signal_is_not_reported_as_an_exit_code(self):
        self._run_fake("import os, signal\nos.kill(os.getpid(), signal.SIGKILL)")
        self.assertEqual(self.window.status.text(), f"Переводчик аварийно завершился (сигнал {9}). См. журнал.")
        self._run_fake("sys.exit(5)")
        self.assertEqual(self.window.status.text(), "Переводчик завершился с кодом 5. См. журнал.")

    def test_the_summary_shows_the_count_the_cache_holds_after_an_early_stop(self):
        state = default_state_path(self.source)
        self.window.output.setText(str(self.directory / "out.txt"))
        # The worker reports its starting count, then records two attempts and dies before its final count.
        code = (event("request_budget", "Запросов в базе · 0", attempts=0, ceiling=None, phase="start")
                + "import sqlite3\n"
                + f"db = sqlite3.connect({str(state)!r})\n"
                + "db.execute('UPDATE request_budget SET attempts = 2 WHERE id = 1')\ndb.commit()\ndb.close()\n"
                + "sys.exit(1)")
        from ai_translator.config import load_config
        from ai_translator.pipeline import open_state
        with open_state(state) as db:
            Requests(db, load_config(None, "codex"))
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            self.window.start("translate")
            self.assertIsNotNone(self.window.process)
            self._until(lambda: self.window.process is None)
        with closing(sqlite3.connect(state)) as db:
            self.assertEqual(read_request_budget(db), (2, None))
        summary = self.window.run_summary.toPlainText()
        self.assertIn("Запросов в базе · 2 · общий лимит не задан.", summary, summary)

    def test_glossary_editor_reports_a_cache_folder_it_cannot_use(self):
        with patch("ai_translator.desktop.default_state_path", side_effect=ValueError("Для служебных файлов "
                                                                                     "требуется обычная папка.")):
            self.window._edit_glossary()
        self.assertEqual(self.window.status.text(),
                         "Не удалось открыть глоссарий. Для служебных файлов требуется обычная папка.")

    def test_an_estimate_after_a_stopped_write_is_not_out_of_date_at_once(self):
        state = default_state_path(self.source)
        calls = []
        with patch("ai_translator.desktop.finish_interrupted_write", side_effect=calls.append):
            state.parent.mkdir(parents=True, exist_ok=True)
            state.touch()
            self.window._plan_file_versions()
        self.assertEqual(calls, [state.resolve()])


class ZeroLimitTests(TestCase):
    def test_a_cache_only_run_says_running_again_will_not_help(self):
        from ai_translator.config import load_config
        with closing(sqlite3.connect(":memory:")) as db:
            requests = Requests(db, load_config(None, "codex"), 0)
            with self.assertRaises(BudgetExceeded) as caught:
                requests._check_budget()
        self.assertIn("лимит запросов на запуск равен 0", str(caught.exception))
        self.assertNotIn("Запустите", str(caught.exception))
        self.assertEqual(caught.exception.option, "--max-calls")
