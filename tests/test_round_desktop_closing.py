"""Closing the window while the work is stopping, and ending a worker left running when the app quits."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication, _worker

SLOW_STOP = r'''
import signal
def slow(*args):
    time.sleep(0.8)
    sys.exit(130)
signal.signal(signal.SIGINT, slow)
print(json.dumps({"event": "progress", "message": "Перевод 1/3", "stage": "Перевод", "current": 1, "total": 3}),
      flush=True)
time.sleep(30)
'''


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class DesktopClosingTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def test_closing_while_the_work_stops_closes_without_asking_again(self):
        asked = []

        def confirm(*args, **kwargs):
            asked.append(args[1])
            return True

        with patch("ai_translator.desktop.worker_command", _worker(SLOW_STOP)), \
                patch("ai_translator.desktop.confirm", side_effect=confirm):
            self.window.start("doctor")
            self._until(lambda: self.window.last_progress is not None)
            self.window.cancel()
            self.assertFalse(self.window.close())
            self.assertEqual(asked, [])
            self.assertTrue(self.window.close_when_finished)
            self._until(lambda: self.window.process is None)
        self.assertFalse(self.window.isVisible())

    def test_a_worker_still_running_is_ended_when_the_app_quits(self):
        with patch("ai_translator.desktop.worker_command", _worker(SLOW_STOP)):
            self.window.start("doctor")
            self._until(lambda: self.window.last_progress is not None)
            process = self.window.process
            self.window.abandon_worker()
            self._until(lambda: self.window.process is None)
        self.assertIsNotNone(process)


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class GlossaryContextTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def test_a_term_opened_by_another_spelling_edits_the_existing_entry(self):
        import json

        from ai_translator.desktop_dialogs import GlossaryDialog
        from ai_translator.pipeline import SamplePair

        path = self.directory / "g.json"
        path.write_text(json.dumps({"王林": {"ru": "Ван Линь", "aliases": ["林"]}}, ensure_ascii=False), encoding="utf-8")
        published = {"ru": "Ван Линь", "forms": [], "aliases": ["小林"]}
        dialog = GlossaryDialog(path, self.window, context=("林", "小林", published,
                                                            SamplePair("小林推开门。", "Ван Линь открыл дверь.")))
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([dialog._cell(row, 0).text() for row in range(dialog.table.rowCount())], ["王林"])
        dialog._content()
