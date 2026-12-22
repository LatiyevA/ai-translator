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
