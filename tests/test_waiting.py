"""The window stays alive during long work, shows how much is ready and lets the person stop it."""

import gc
import threading
import time
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import _isolation  # noqa: F401  # keeps the run away from the real cache key

from ai_translator import console, together
from ai_translator.joining import join_folder
from ai_translator.together import Stopped, for_each, watched

try:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QProgressDialog, QPushButton
    from ai_translator import desktop_waiting
    from ai_translator.desktop_checking import CheckDialog
    from ai_translator.desktop_waiting import awaited
except ModuleNotFoundError as exc:
    if exc.name not in {"PySide6", "shiboken6"}:
        raise
    QApplication = None

TEXTS = [(str(number), "") for number in range(450)]


def _joined(one: str, other: str) -> str:
    return one + other


class WatchedTests(TestCase):
    def test_the_work_tells_how_much_is_ready(self):
        told: list[tuple[int, int]] = []
        with watched(lambda done, amount: told.append((done, amount))):
            self.assertEqual(for_each(_joined, TEXTS), [one for one, _ in TEXTS])
        self.assertEqual(told, [(200, 450), (400, 450), (450, 450)])
        for_each(_joined, TEXTS)
        self.assertEqual(len(told), 3)

    def test_a_folder_is_joined_file_by_file(self):
        seen: list[tuple[int, int]] = []
        with TemporaryDirectory() as folder:
            for number in range(1, 4):
                (Path(folder) / f"第{number}章.txt").write_text("他走了。", encoding="utf-8")
            with watched(lambda done, amount: seen.append((done, amount))):
                self.assertEqual(len(join_folder(Path(folder)).files), 3)
        self.assertEqual(seen, [(0, 3), (1, 3), (2, 3)])

    def test_the_work_can_be_stopped(self):
        def stop(done: int, amount: int) -> None:
            raise Stopped

        with watched(stop), self.assertRaises(Stopped):
            for_each(_joined, TEXTS)
        with watched(stop), patch.object(together, "LEAST", 100), patch.object(together, "_in_processes", side_effect=Stopped), self.assertRaises(Stopped):
            for_each(_joined, TEXTS)


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class WaitingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_closed_windows_are_thrown_away_by_the_thread_of_the_window(self):
        """Qt crashes when a widget is destroyed in the thread of the work, where Python would tidy after it."""
        thrown: list[threading.Thread] = []

        class Closed:
            def __init__(self) -> None:
                self.itself = self

            def __del__(self) -> None:
                thrown.append(threading.current_thread())

        gc.collect()
        Closed()
        kept = awaited(None, "Проверка…", lambda: [[] for _ in range(300_000)])
        self.assertEqual(len(kept), 300_000)
        self.assertTrue(gc.isenabled())
        gc.collect()
        self.assertEqual(thrown, [threading.main_thread()])
        with self.assertRaises(ValueError):
            awaited(None, "Проверка…", lambda: int("не число"))
        self.assertTrue(gc.isenabled())

    def test_the_result_and_the_error(self):
        self.assertEqual(awaited(None, "Работа…", lambda: 5), 5)
        with self.assertRaisesRegex(ValueError, "нет книги"):
            awaited(None, "Работа…", lambda: (_ for _ in ()).throw(ValueError("нет книги")))
        self.assertIsNone(QApplication.overrideCursor())

    def test_the_window_lives_and_stops_the_work(self):
        seen: list[tuple[str, int]] = []

        def look() -> None:
            dialog = next((widget for widget in QApplication.topLevelWidgets() if isinstance(widget, QProgressDialog) and widget.isVisible()), None)
            if dialog is not None and dialog.maximum() == 450 and not seen:
                seen.append((dialog.labelText(), dialog.value()))
                dialog.findChild(QPushButton).click()

        def slowly(one: str, other: str) -> str:
            time.sleep(0.002)
            return one

        timer = QTimer()
        timer.timeout.connect(look)
        timer.start(20)
        self.addCleanup(timer.stop)
        with patch.object(desktop_waiting, "_SHOWN_AFTER", 1), self.assertRaises(Stopped):
            awaited(None, "Проверка перевода…", lambda: [for_each(slowly, TEXTS) for _ in range(20)])
        self.assertEqual(seen[0][0], "Проверка перевода…")
        self.assertIn(seen[0][1], (200, 400, 450))
        self.assertIsNone(QApplication.overrideCursor())

    def test_a_stopped_save_leaves_no_file(self):
        with TemporaryDirectory() as folder:
            (book := Path(folder) / "перевод.txt").write_text("Глава 1\nОн  сказал : \"да\".\n", encoding="utf-8")
            dialog = CheckDialog(None, book, None, None)
            self.addCleanup(dialog.deleteLater)
            target = Path(folder) / "новый.txt"
            with patch("ai_translator.desktop_checking.QFileDialog.getSaveFileName", return_value=(str(target), "")), patch("ai_translator.desktop_checking.awaited", side_effect=Stopped):
                dialog._put_right()
            self.assertFalse(target.exists())
            self.assertEqual(dialog.saved.text(), "Остановлено, файл не сохранён.")
            self.assertEqual([path.name for path in Path(folder).iterdir()], ["перевод.txt"])


class CountedTests(TestCase):
    def test_only_a_terminal_gets_the_line(self):
        class Terminal(StringIO):
            def isatty(self) -> bool:
                return True

        for stream, quiet, told in ((Terminal(), False, True), (Terminal(), True, False), (StringIO(), False, False)):
            with self.subTest(quiet=quiet, terminal=stream.isatty()), patch("sys.stderr", stream), patch.object(console, "LEAST", 100):
                with console.counted("Проверено абзацев", quiet):
                    for_each(_joined, TEXTS)
                self.assertEqual("\rПроверено абзацев: 44 %\rПроверено абзацев: 88 %\rПроверено абзацев: 100 %\r" in stream.getvalue(), told)
                self.assertEqual(stream.getvalue().endswith(" \r"), told)
