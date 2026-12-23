"""Round 232: the last sample of the same text stays at hand, so two models or styles can be compared."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from unittest import TestCase, skipIf

import test_fixes_desktop as base
from test_fixes_desktop import QApplication

from ai_translator.pipeline import SamplePair


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class EarlierSampleTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def versions(self):
        version = self.window.preview.version
        return [version.itemData(index) for index in range(version.count())]

    def show(self, *texts, made_with="", **options):
        self.window.preview.set_pairs(None, [])
        pairs = [SamplePair(original, text, *([text, text] if options else [])) for original, text in texts]
        self.window.preview.set_pairs(Path("проба.txt"), pairs, versions_enabled=bool(options), made_with=made_with)

    def test_the_last_sample_is_a_version_of_the_next_one(self):
        preview = self.window.preview
        self.show(("他走了。", "Он ушёл."), ("天亮了。", "Рассвело."), made_with="Codex, a")
        self.assertEqual(self.versions(), ["translation"])
        self.show(("他走了。", "Он удалился."), ("天亮了。", "Рассвело."), ("雨停了。", "Дождь стих."), made_with="Claude, b", edit=True)
        self.assertEqual(self.versions(), ["translation", "draft", "edited", "earlier"])
        self.assertEqual(preview.version.itemText(3), "Прошлая проба · Codex, a")
        preview.version.setCurrentIndex(3)
        self.assertEqual(preview.translation.toPlainText(), "Он ушёл.")
        html = preview.overview
        preview.whole.setChecked(True)
        self.assertIn("Прошлая проба", html.toPlainText())
        self.assertIn("Он ушёл.", html.toPlainText())
        self.assertIn("Без изменений.", html.toPlainText())
        preview.whole.setChecked(False)
        # The same answers again, from the cache, do not push the other sample out.
        self.show(("他走了。", "Он удалился."), ("天亮了。", "Рассвело."), made_with="Claude, b")
        self.assertEqual(self.versions(), ["translation", "earlier"])
        self.assertFalse(preview.version_row.isHidden())
        self.show(("别的书。", "Другая книга."))
        self.assertEqual(self.versions(), ["translation"])
        self.assertTrue(preview.version_row.isHidden())
