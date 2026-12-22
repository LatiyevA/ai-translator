"""Progress with parallel lanes: steps reported at the same moment set the pace, and the bar never moves back."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import re
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class DesktopProgressTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def report(self, at: float, current: int, total: int, stage: str) -> None:
        with patch("ai_translator.desktop.monotonic", return_value=at):
            self.window._show_progress(current, total, f"{stage} {current}/{total}", stage)

    def remaining(self) -> int:
        found = re.search(r"осталось ≈ (\d+):(\d+)", self.window.progress.format())
        self.assertIsNotNone(found)
        return int(found[1]) * 60 + int(found[2])

    def test_steps_of_four_lanes_at_once_set_the_pace(self):
        self.window.job_started = 0.0
        step = 0
        for second in range(3):
            for _ in range(4):
                step += 1
                self.report(1.0 + second, step, 20, "Перевод")
        # Four steps a second: eight steps are left, so about two seconds, not eight.
        self.assertLessEqual(self.remaining(), 3)

    def test_a_burst_from_the_cache_does_not_set_the_pace(self):
        self.window.job_started = 0.0
        for step in range(1, 11):
            self.report(0.5, step, 20, "Перевод")
        self.assertNotIn("осталось", self.window.progress.format())
        self.report(10.5, 11, 20, "Перевод")
        self.report(20.5, 12, 20, "Перевод")
        self.assertGreaterEqual(self.remaining(), 60)

    def test_the_bar_does_not_move_back_between_interleaved_stages(self):
        self.window.job_started = 0.0
        values = []
        for at, (stage, current) in enumerate((("Перевод", 1), ("Перевод", 2), ("Редактура", 1), ("Перевод", 3),
                                               ("Редактура", 2), ("Редактура", 3))):
            self.report(float(at), current, 6, stage)
            values.append(self.window.progress.value())
        self.assertEqual(values, sorted(values))
