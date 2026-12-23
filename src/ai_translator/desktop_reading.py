"""The finished book in the window: the original beside the translation, a chapter at a time."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .fixes import _searched

READING_EMPTY = "После перевода здесь можно читать книгу рядом с оригиналом."
# Rows with wrapped text are measured one by one, so a long chapter is shown in parts.
ROWS_SHOWN = 150


class ReadingView(QWidget):
    def __init__(self):
        super().__init__()
        self.pairs: list[tuple[str, str, str]] = []
        # Where the parts start and end among the pairs.
        self.parts: list[tuple[int, int]] = []
        self.empty = QLabel(READING_EMPTY)
        self.empty.setWordWrap(True)
        self.empty.setTextFormat(Qt.TextFormat.PlainText)
        self.chapter = QComboBox()
        self.chapter.setAccessibleName("Глава для чтения")
        self.chapter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.chapter.setMinimumContentsLength(12)
        self.previous, self.next = QPushButton("Назад"), QPushButton("Вперёд")
        self.search = QLineEdit()
        self.search.setAccessibleName("Поиск в книге")
        self.search.setPlaceholderText("Найти в переводе или оригинале, Enter — дальше")
        self.search.setClearButtonEnabled(True)
        self.fix = QPushButton("Исправить абзац…")
        self.fix.setToolTip("Перевести заново выбранный абзац")
        self.found = QLabel()
        self.found.setTextFormat(Qt.TextFormat.PlainText)
        self.table = QTableWidget(0, 2)
        self.table.setAccessibleName("Оригинал и перевод")
        self.table.setHorizontalHeaderLabels(("Оригинал", "Перевод"))
        self.table.verticalHeader().hide()
        self.table.setWordWrap(True)
        self.table.setStyleSheet("QTableView::item { padding: 5px; }")
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setTabKeyNavigation(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout = QVBoxLayout(self)
        layout.addWidget(self.empty)
        self.load = QPushButton("Открыть переведённую книгу")
        self.load.setToolTip("Показать готовый перевод из кеша. Новых запросов нет, файлы не меняются.")
        layout.addWidget(self.load, alignment=Qt.AlignmentFlag.AlignLeft)
        top, bottom = QHBoxLayout(), QHBoxLayout()
        top.addWidget(self.previous)
        top.addWidget(self.chapter, 1)
        top.addWidget(self.next)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        bottom.addWidget(self.search, 1)
        bottom.addWidget(self.found)
        bottom.addWidget(self.fix)
        layout.addLayout(bottom)
        # Keeps the line and the button at the top while there is no book.
        layout.addStretch()
        self.measure = QTimer(self, singleShot=True, interval=50)
        self.measure.timeout.connect(self.table.resizeRowsToContents)
        self.table.horizontalHeader().sectionResized.connect(lambda *_: self.measure.start())
        self.chapter.currentIndexChanged.connect(self._show_part)
        self.previous.clicked.connect(lambda: self.chapter.setCurrentIndex(self.chapter.currentIndex() - 1))
        self.next.clicked.connect(lambda: self.chapter.setCurrentIndex(self.chapter.currentIndex() + 1))
        self.search.returnPressed.connect(self.find_next)
        self.search.textChanged.connect(self.found.clear)
        self.table.itemSelectionChanged.connect(lambda: self.fix.setEnabled(self.original() != ""))
        self.set_pairs([])

    def set_pairs(self, pairs: list[tuple[str, str, str]], *, keep_place: bool = False) -> None:
        """Show a book; with ``keep_place`` the reader stays at the row, as after the fix of one paragraph."""
        place = self._place() if keep_place and len(pairs) == len(self.pairs) else 0
        self.pairs, self.parts = pairs, []
        titles = []
        start = 0
        for index in range(1, len(pairs) + 1):
            if index == len(pairs) or pairs[index][0] != pairs[start][0]:
                for number, first in enumerate(range(start, index, ROWS_SHOWN), 1):
                    self.parts.append((first, min(index, first + ROWS_SHOWN)))
                    titles.append((pairs[start][0] or "Начало книги") + (f" · часть {number}" if index - start > ROWS_SHOWN else ""))
                start = index
        blocked = self.chapter.blockSignals(True)
        self.chapter.clear()
        self.chapter.addItems(titles)
        self.chapter.blockSignals(blocked)
        self.search.clear()
        for widget in (self.empty, self.load):
            widget.setVisible(not pairs)
        for widget in (self.chapter, self.previous, self.next, self.table, self.search, self.found, self.fix):
            widget.setVisible(bool(pairs))
        self._go_to(place) if place else self._show_part()

    def _place(self) -> int:
        """The number of the chosen pair, or of the first one on the page."""
        part = self.chapter.currentIndex()
        return self.parts[part][0] + max(0, self.table.currentRow()) if 0 <= part < len(self.parts) else 0

    def _show_part(self, *_) -> None:
        part = self.chapter.currentIndex()
        self.previous.setEnabled(part > 0)
        self.next.setEnabled(part + 1 < len(self.parts))
        start, end = self.parts[part] if part >= 0 else (0, 0)
        self.table.clearContents()
        self.table.setCurrentCell(-1, -1)
        self.table.setRowCount(end - start)
        for row, pair in enumerate(self.pairs[start:end]):
            for column, text in enumerate(pair[1:]):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                self.table.setItem(row, column, item)
        self.table.resizeRowsToContents()
        self.table.scrollToTop()
        self.fix.setEnabled(False)

    def _go_to(self, place: int) -> None:
        part = next(number for number, (start, end) in enumerate(self.parts) if start <= place < end)
        if part != self.chapter.currentIndex():
            self.chapter.setCurrentIndex(part)
        elif not self.table.rowCount():
            self._show_part()
        row = place - self.parts[part][0]
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 1), QAbstractItemView.ScrollHint.PositionAtCenter)

    def find_next(self) -> None:
        """Go to the next paragraph with the words, from the start again after the last one."""
        wanted = " ".join(self.search.text().split()).casefold().replace("ё", "е")
        if not wanted or not self.pairs:
            return
        chosen = self.table.currentRow() >= 0 and self.table.selectedItems()
        first = self._place() + (1 if chosen else 0)
        found = [place for place, (_, original, translation) in enumerate(self.pairs)
                 if any(wanted in " ".join(text.split()).casefold().replace("ё", "е") for text in (original, translation))]
        if not found:
            self.found.setText("Не найдено")
            return
        place = next((place for place in found if place >= first), found[0])
        self._go_to(place)
        self.found.setText(f"{found.index(place) + 1} из {len(found)}")

    def show_original(self, phrase: str) -> bool:
        """Go to the first paragraph whose original has the phrase, such as the opening that the proofreading quotes."""
        wanted = _searched(phrase)
        place = next((place for place, (_, original, _) in enumerate(self.pairs) if wanted and wanted in _searched(original)), None)
        if place is not None:
            self._go_to(place)
        return place is not None

    def original(self) -> str:
        """The original of the chosen paragraph."""
        part, row = self.chapter.currentIndex(), self.table.currentRow()
        return self.pairs[self.parts[part][0] + row][1] if part >= 0 and row >= 0 and self.table.selectedItems() else ""
