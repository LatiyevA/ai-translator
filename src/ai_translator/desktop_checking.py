"""The window that checks anyone's ready translation against the original, without a model."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout

from . import desktop_dialogs as dialogs
from .checking import Check
from .desktop_panels import EnterSafeDialog
from .errors import describe
from .publication import validate_job_paths, write_outputs

BOOKS = "Книги (*.txt *.epub *.fb2 *.fb2.zip *.docx *.html *.htm)"
# A longer list is read in the file.
ROWS_SHOWN = 1000


class CheckDialog(EnterSafeDialog):
    """The places where a ready translation and its original part ways, and what can be saved of the two."""

    def __init__(self, original: Path, translation: Path, encoding: str | None, glossary: Path | None, parent=None):
        super().__init__(parent)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.check = Check(original, translation, encoding, glossary)
        finally:
            QApplication.restoreOverrideCursor()
        self.protected = [original, translation, *([glossary] if glossary else [])]
        self.translation = translation
        self.setWindowTitle(f"Проверка перевода · {translation.name}")
        self.resize(1000, 560)
        found = self.check.found
        self.summary = QLabel(self.check.summary() + (f" Показаны первые {ROWS_SHOWN}, остальные есть в списке." if len(found) > ROWS_SHOWN else ""))
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.table = QTableWidget(min(len(found), ROWS_SHOWN), 4)
        self.table.setAccessibleName("Места, которые стоит проверить")
        self.table.setHorizontalHeaderLabels(["Место", "Замечание", "Перевод", "Оригинал"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row, (pair, _, reason) in enumerate(found[:ROWS_SHOWN]):
            for column, text in enumerate((f"{pair.chapter or 'Начало книги'}\nабзац {pair.place}", reason, pair.translation[:400], pair.source[:200])):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self.save_places, self.save_names, self.save_table = QPushButton("Сохранить список…"), QPushButton("Сохранить имена…"), QPushButton("Сохранить таблицей…")
        self.save_places.setEnabled(bool(found))
        self.save_names.setToolTip("Глоссарий с именами, как их пишет этот перевод. С ним следующий том назовёт героев так же.")
        self.save_table.setToolTip("Оригинал и перевод по абзацам, для Excel или программы переводчика")
        self.save_places.clicked.connect(lambda: self._save("Сохранить список мест", ".check.txt", "Текст (*.txt)", self.check.write_places))
        self.save_names.clicked.connect(self._save_names)
        self.save_table.clicked.connect(lambda: self._save("Сохранить таблицу «оригинал и перевод»", ".table.xlsx",
                                                          "Excel (*.xlsx);;CSV (*.csv);;Память переводов (*.tmx)", self.check.write_table))
        close = QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        self.saved = QLabel()
        self.saved.setTextFormat(Qt.TextFormat.PlainText)
        self.saved.setWordWrap(True)
        bottom = QHBoxLayout()
        for button in (self.save_places, self.save_names, self.save_table):
            bottom.addWidget(button)
        bottom.addStretch()
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.summary)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.saved)
        layout.addLayout(bottom)

    def _save_names(self) -> None:
        if not self.check.names:
            self.saved.setText("Имён, которые повторяются в переводе и которых нет в глоссарии, не нашлось.")
            return
        self._save("Сохранить имена из перевода", ".names.json", "Глоссарий (*.json);;Excel (*.xlsx);;CSV (*.csv)", self.check.write_names)

    def _save(self, title: str, ending: str, kinds: str, write: Callable[..., None]) -> None:
        name = self.translation.name
        for suffix in (".fb2.zip", self.translation.suffix):
            name = name.removesuffix(suffix)
        filename, chosen = QFileDialog.getSaveFileName(self, title, str(self.translation.with_name(name + ending)), kinds,
                                                       options=QFileDialog.Option.DontConfirmOverwrite)
        if not filename:
            return
        path = Path(filename)
        offered = [kind.partition("*")[2].rstrip(")") for kind in kinds.split(";;")]
        if path.suffix.lower() not in offered:
            path = path.with_name(path.name + next((kind for kind in offered if kind in chosen), offered[0]))
        try:
            validate_job_paths(self.protected, None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not dialogs._confirm_replace(self, "Заменить файл?", str(path)):
                return
            write_outputs([(path, lambda target: write(target, kind=path.suffix.lower()))], force=force)
        except (ValueError, OSError) as exc:
            self.saved.setText(f"Не удалось сохранить. {describe(exc)}")
            return
        self.saved.setText(f"Сохранено · {path.name}")
