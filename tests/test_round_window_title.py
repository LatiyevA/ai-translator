"""Round 235: the title of the window tells how the work goes while the reader is in another program."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication, _worker


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class WindowTitleTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def run_worker(self, code, *, active, action="translate"):
        window, titles = self.window, []
        window.windowTitleChanged.connect(titles.append)
        with patch("ai_translator.desktop.worker_command", side_effect=_worker(code)), \
                patch.object(window, "isActiveWindow", return_value=active), patch.object(QApplication, "alert") as alert:
            window.start(action)
            self._until(lambda: window.process is None)
        return titles, alert.called

    def test_progress_and_the_end(self):
        name = self.source.name
        progress = "import json; print(json.dumps({'event': 'progress', 'message': 'Перевод 3/12', 'current': 3, 'total': 12, 'stage': 'Перевод'}), flush=True)\n"
        self.assertEqual(self.run_worker(progress, active=False), ([f"Перевод 3/12 · {name}", f"Готово · {name}"], True))
        self.assertEqual(self.run_worker(progress + "raise SystemExit(1)", active=False),
                         ([f"Перевод 3/12 · {name}", f"Не завершено · {name}"], True))
        # Whoever looks at the window needs no call, and neither does a check of the sign-in.
        self.assertEqual(self.run_worker(progress, active=True), ([f"Перевод 3/12 · {name}", "Литературный перевод"], False))
        self.assertEqual(self.run_worker("", active=False, action="inspect"), ([], False))
