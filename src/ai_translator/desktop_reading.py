"""The finished book in the window: the original beside the translation, a chapter at a time."""

import re
from collections.abc import Iterable

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .fixes import _searched, equal_numbers, other_texts

READING_EMPTY = "После перевода здесь можно читать книгу рядом с оригиналом."
# Rows with wrapped text are measured one by one, so a long chapter is shown in parts.
ROWS_SHOWN = 150
# Seen on a light and on a dark table alike.
DOUBTFUL = QColor(255, 170, 0, 60)
# The points a reader may add to the size of the text, or take from it.
ZOOM = range(-3, 13)


def _written(text: str) -> re.Pattern:
    """Finds the words of ``text`` as the search does, though only whole ones: «кот» is not in «который».

    Capital letters typed on purpose count, so the replacement of «Лев» leaves the animal alone.
    """
    words = r"\s+".join("".join("[её]" if letter in "её" else "[ЕЁ]" if letter in "ЕЁ" else re.escape(letter) for letter in word) for word in text.split())
    # A word that stands beside a sign of its own ends there: «— Да» needs no break before the dash.
    first, last = (r"\b" if letter.isalnum() else "" for letter in (text.strip()[0], text.strip()[-1]))
    return re.compile(f"{first}{words}{last}", 0 if text != text.lower() else re.IGNORECASE)


class _ParagraphEditor(QStyledItemDelegate):
    """Edits a paragraph with its lines wrapped as the reader sees them; Enter ends the edit, as in a table."""

    def createEditor(self, parent, option, index):  # noqa: N802
        editor = QPlainTextEdit(parent)
        editor.setTabChangesFocus(True)
        return editor

    def setEditorData(self, editor, index):  # noqa: N802
        editor.setPlainText(index.data())
        editor.selectAll()
        editor.moveCursor(editor.textCursor().MoveOperation.End)

    def setModelData(self, editor, model, index):  # noqa: N802
        model.setData(index, " ".join(editor.toPlainText().split()))

    def updateEditorGeometry(self, editor, option, index):  # noqa: N802
        # Room for a longer text and the frame of the field.
        editor.setGeometry(option.rect.adjusted(0, 0, 0, 40))

    def eventFilter(self, editor, event):  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.commitData.emit(editor)
            self.closeEditor.emit(editor)
            return True
        return super().eventFilter(editor, event)


class ReadingView(QWidget):
    # The reader wants the texts typed into the table put into the book.
    apply_edits = Signal()
    # The reader wants the model's own translation of the chosen paragraph back.
    take_back = Signal()
    zoomed = Signal(int)
    # The reader has looked at the marked paragraph and finds it right.
    is_right = Signal()
    # The reader wants to choose a table with another translation of the book.
    choose_table = Signal()

    def __init__(self):
        super().__init__()
        self.pairs: list[tuple[str, str, str]] = []
        # The reader's own texts that are not in the book yet, by the number of the pair.
        self.edits: dict[int, str] = {}
        # What the proofreading says of the paragraphs, by the number of the pair.
        self.doubts: dict[int, str] = {}
        self.remarks: dict[int, str] = {}
        # Which rows of the report speak of a paragraph.
        self.rows_of: dict[int, list[int]] = {}
        # The number of every pair among those with the same original, 0 for the only one; counted when first asked for.
        self.same: list[int] = []
        self.words: list[str] = []
        self.zoom = 0
        # The translation that an earlier run in this window has shown, and the one that stands beside the book now.
        self.earlier: list[tuple[str, str, str]] = []
        self.rival: list[tuple[str, str, str]] = []
        # What the other translation says where it differs, by the number of the pair.
        self.other: dict[int, str] = {}
        # Where the reader stopped the last time, until the page is on the screen and can be scrolled there.
        self.waiting: int | None = None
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
        self.replacing = QPushButton("Замена")
        self.replacing.setCheckable(True)
        self.replacing.setToolTip("Заменить найденные слова в переводе")
        self.replacement = QLineEdit()
        self.replacement.setAccessibleName("Заменить на")
        self.replacement.setPlaceholderText("Заменить на")
        self.replace_one, self.replace_all = QPushButton("Заменить"), QPushButton("Заменить везде")
        self.replace_one.setToolTip("Заменить в выбранном абзаце и перейти к следующему")
        self.replace_all.setToolTip("Меняются целые слова во всём переводе. Другие формы слова замените отдельно, а для имён есть действие «Заменить имя».")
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
        self.table.setToolTip("Чтобы исправить перевод, дважды щёлкните по нему")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setItemDelegate(_ParagraphEditor(self.table))
        self.table.itemChanged.connect(self._edited)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(lambda point: self._show_menu(self.table.viewport().mapToGlobal(point)))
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
        self.check = QPushButton("Проверить чужой перевод…")
        self.check.setToolTip("Сверить с этой книгой её перевод из другого источника: числа, имена вещей, отрицания, потерянные абзацы. Если книга не выбрана, перевод проверяется сам по себе: согласование слов, имена, род героев, главы. Модель не нужна.")
        layout.addWidget(self.check, alignment=Qt.AlignmentFlag.AlignLeft)
        self.unite = QPushButton("Соединить готовые книги…")
        self.unite.setToolTip("Собрать одну книгу из переведённых томов серии или из частей, которые вы переводили по очереди. Одну книгу можно сохранить в другом формате. Модель не нужна.")
        layout.addWidget(self.unite, alignment=Qt.AlignmentFlag.AlignLeft)
        top, middle, bottom = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        top.addWidget(self.previous)
        top.addWidget(self.chapter, 1)
        top.addWidget(self.next)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        self.reason = QLabel()
        self.reason.setTextFormat(Qt.TextFormat.PlainText)
        self.reason.setWordWrap(True)
        self.right = QPushButton("Здесь всё верно")
        self.right.setToolTip("Больше не отмечать это место, пока его перевод не изменится")
        self.right.clicked.connect(self.is_right)
        doubt = QHBoxLayout()
        doubt.addWidget(self.reason, 1)
        doubt.addWidget(self.right)
        layout.addLayout(doubt)
        middle.addWidget(self.search, 1)
        self.worn = QPushButton("Обороты")
        self.worn.setToolTip("Обороты, которые перевод повторяет слишком часто: выберите, чтобы пройти по ним")
        self.worn.setMenu(QMenu(self.worn))
        self.worn.hide()
        middle.addWidget(self.worn)
        middle.addWidget(self.found)
        middle.addWidget(self.replacing)
        layout.addLayout(middle)
        self.replace_row = QWidget()
        row = QHBoxLayout(self.replace_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.replacement, 1)
        row.addWidget(self.replace_one)
        row.addWidget(self.replace_all)
        self.replace_row.hide()
        layout.addWidget(self.replace_row)
        self.replacing.toggled.connect(self.replace_row.setVisible)
        self.replacement.returnPressed.connect(self.replace_here)
        self.replace_one.clicked.connect(self.replace_here)
        self.replace_all.clicked.connect(self.replace_everywhere)
        for field in (self.search, self.replacement):
            field.textChanged.connect(self._can_replace)
        self._can_replace()
        self.next_doubt = QPushButton("Следующее замечание")
        self.next_doubt.setToolTip("Перейти к абзацу, который вычитка советует проверить")
        self.next_doubt.clicked.connect(self.find_doubt)
        self.apply = QPushButton()
        self.apply.setToolTip("Записать ваши тексты абзацев в книгу. Новых запросов нет.")
        self.apply.clicked.connect(self.apply_edits)
        self.drop_edits = QPushButton("Отменить правки")
        self.drop_edits.setToolTip("Убрать ваши тексты, которых ещё нет в книге")
        self.drop_edits.clicked.connect(self._drop_edits)
        self.save = QPushButton("Сохранить таблицей…")
        self.save.setToolTip("Оригинал и перевод по абзацам, для Excel или редактора. Исправленную таблицу можно вернуть в книгу.")
        self.compare = QPushButton("Сравнить")
        self.compare.setToolTip("Показать рядом другой перевод этой книги и взять из него лучшие абзацы")
        choices = QMenu(self.compare)
        self.compare_earlier = choices.addAction("С прежним переводом", lambda: self.compare_with(self.earlier))
        self.compare_table = choices.addAction("С другой книгой или таблицей…", self.choose_table.emit)
        self.compare_end = choices.addAction("Убрать сравнение", lambda: self.compare_with([]))
        self.compare.setMenu(choices)
        choices.aboutToShow.connect(self._compare_choices)
        self.next_other = QPushButton("Следующее отличие")
        self.next_other.setToolTip("Перейти к абзацу, который в другом переводе звучит иначе. Двойной щелчок по нему берёт его в книгу.")
        self.next_other.clicked.connect(lambda: self._find_among(list(self.other)))
        self.next_other.hide()
        self.table.cellDoubleClicked.connect(lambda row, column: self.take_other() if column == 2 else None)
        bottom.addWidget(self.save)
        bottom.addWidget(self.compare)
        bottom.addWidget(self.next_doubt)
        bottom.addStretch()
        bottom.addWidget(self.fix)
        layout.addLayout(bottom)
        # A line of their own, so the window does not grow wider with the first edit.
        edits = QHBoxLayout()
        edits.addWidget(self.next_other)
        edits.addStretch()
        edits.addWidget(self.drop_edits)
        edits.addWidget(self.apply)
        layout.addLayout(edits)
        # Keeps the line and the button at the top while there is no book.
        layout.addStretch()
        self.measure = QTimer(self, singleShot=True, interval=50)
        self.measure.timeout.connect(self.table.resizeRowsToContents)
        self.table.horizontalHeader().sectionResized.connect(lambda *_: self.measure.start())
        self.chapter.currentIndexChanged.connect(self._turned)
        self.previous.clicked.connect(lambda: self.chapter.setCurrentIndex(self.chapter.currentIndex() - 1))
        self.next.clicked.connect(lambda: self.chapter.setCurrentIndex(self.chapter.currentIndex() + 1))
        self.search.returnPressed.connect(self.find_next)
        self.search.textChanged.connect(self.found.clear)
        self.table.itemSelectionChanged.connect(self._chosen)
        for key, act in ((QKeySequence.StandardKey.Find, self._start_search), (QKeySequence.StandardKey.FindNext, self.find_next),
                         (QKeySequence.StandardKey.Replace, self._start_replacing), ("Ctrl++", lambda: self.set_zoom(self.zoom + 1)),
                         ("Ctrl+=", lambda: self.set_zoom(self.zoom + 1)), ("Ctrl+-", lambda: self.set_zoom(self.zoom - 1)),
                         ("Ctrl+0", lambda: self.set_zoom(0))):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(act)
        self.set_pairs([])

    def set_pairs(self, pairs: list[tuple[str, str, str]], *, keep_place: bool = False) -> None:
        """Show a book; with ``keep_place`` the reader stays at the row, as after the fix of one paragraph."""
        self.waiting = None
        same = keep_place and len(pairs) == len(self.pairs)
        place = self._place() if same else 0
        # A text that has reached the book, or a paragraph that has changed since, is no edit any more.
        self.edits = {number: text for number, text in self.edits.items() if pairs[number] == self.pairs[number]} if same else {}
        self.doubts = {number: reason for number, reason in self.doubts.items() if pairs[number] == self.pairs[number]} if same else {}
        self.next_doubt.setVisible(bool(self.doubts))
        self.pairs, self.parts, self.same, self.words = pairs, [], [], []
        if not keep_place:
            self.earlier, self.rival = [], []
            self.set_worn([])
        self._set_other()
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
        for widget in (self.empty, self.load, self.check, self.unite):
            widget.setVisible(not pairs)
        for widget in (self.chapter, self.previous, self.next, self.table, self.search, self.found, self.fix, self.save, self.replacing, self.compare):
            widget.setVisible(bool(pairs))
        self.replacing.setChecked(bool(pairs) and self.replacing.isChecked())
        self._show_part()
        if place:
            self._go_to(place)
        self._count_edits()

    def _place(self) -> int:
        """The number of the chosen pair, or of the first one on the page."""
        part = self.chapter.currentIndex()
        return self.parts[part][0] + max(0, self.table.currentRow()) if 0 <= part < len(self.parts) else 0

    def _compare_choices(self) -> None:
        self.compare_earlier.setEnabled(bool(self.earlier))
        self.compare_end.setEnabled(bool(self.rival))

    def compare_with(self, pairs: list[tuple[str, str, str]]) -> int:
        """Put another translation of the book beside this one; says how many paragraphs differ."""
        self.rival = pairs
        self._set_other()
        self._redraw()
        self.found.setText(f"Отличий: {len(self.other)}" if pairs else "")
        return len(self.other)

    def _set_other(self) -> None:
        self.other = other_texts(self.pairs, self.rival) if self.rival else {}
        self.next_other.setVisible(bool(self.other))
        blocked = self.table.blockSignals(True)
        self.table.setColumnCount(3 if self.rival else 2)
        if self.rival:
            self.table.setHorizontalHeaderLabels(("Оригинал", "Перевод", "Другой перевод"))
        self.table.blockSignals(blocked)

    def take_other(self) -> None:
        """Put the paragraph of the other translation into the book as an edit of the reader."""
        row = self.table.currentRow()
        if row >= 0 and (text := self.other.get(self._place())):
            self.table.item(row, 1).setText(text)

    def set_zoom(self, points: int) -> None:
        """Make the text larger by so many points, or smaller."""
        points = min(max(points, ZOOM[0]), ZOOM[-1])
        if points == self.zoom:
            return
        top = self.top()
        self.zoom = points
        font = self.font()
        font.setPointSizeF(max(5.0, font.pointSizeF() + points))
        self.table.setFont(font)
        self.table.resizeRowsToContents()
        if self.waiting is None:
            self._scroll_to(top)
        self.zoomed.emit(points)

    def top(self) -> int:
        """The number of the pair at the top of the page."""
        if self.waiting is not None:
            return self.waiting
        part = self.chapter.currentIndex()
        return self.parts[part][0] + max(0, self.table.rowAt(0)) if 0 <= part < len(self.parts) else 0

    def go_back_to(self, place: int) -> None:
        """Open the page where the reader stopped the last time, as soon as it is shown."""
        if 0 < place < len(self.pairs):
            self.waiting = place
            if self.table.isVisible():
                self._scroll_to(place)

    def _scroll_to(self, place: int) -> None:
        self.waiting = None
        for number, (start, end) in enumerate(self.parts):
            if start <= place < end:
                self.chapter.setCurrentIndex(number)
                self.table.scrollToItem(self.table.item(place - start, 1), QAbstractItemView.ScrollHint.PositionAtTop)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        # The rows get their heights once the table has its width.
        QTimer.singleShot(0, self, self._shown)

    def _shown(self) -> None:
        if self.waiting is not None and self.table.isVisible():
            place = self.waiting
            self.table.resizeRowsToContents()
            self._scroll_to(place)

    def _chosen(self) -> None:
        chosen = bool(self.table.selectedItems())
        self.fix.setEnabled(chosen)
        reason = self.doubts.get(self._place(), "") if chosen else ""
        self.reason.setText(reason)
        for widget in (self.reason, self.right):
            widget.setVisible(bool(reason))

    def menu(self) -> QMenu:
        """What can be done with the chosen paragraph."""
        menu, row = QMenu(self), self.table.currentRow()
        for name, act in (
            ("Вписать свой текст", lambda: self.table.editItem(self.table.item(row, 1))),
            ("Исправить абзац…", self.fix.click),
            ("Вернуть прежний перевод", self.take_back.emit),
            ("Копировать перевод", lambda: QGuiApplication.clipboard().setText(self.table.item(row, 1).text())),
            ("Копировать оригинал", lambda: QGuiApplication.clipboard().setText(self.table.item(row, 0).text())),
        ):
            menu.addAction(name, act)
        if self._place() in self.other:
            menu.addAction("Взять другой перевод", self.take_other)
        menu.addSeparator()
        menu.addAction("Текст крупнее · Ctrl++", lambda: self.set_zoom(self.zoom + 1))
        menu.addAction("Текст мельче · Ctrl+-", lambda: self.set_zoom(self.zoom - 1))
        return menu

    def _show_menu(self, place) -> None:
        if self.table.selectedItems():
            menu = self.menu()
            menu.exec(place)
            menu.deleteLater()

    def _turned(self) -> None:
        # A chapter chosen by the reader matters more than the page of the last time.
        self.waiting = None
        self._show_part()

    def _show_part(self) -> None:
        part = self.chapter.currentIndex()
        self.previous.setEnabled(part > 0)
        self.next.setEnabled(part + 1 < len(self.parts))
        start, end = self.parts[part] if part >= 0 else (0, 0)
        blocked = self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setCurrentCell(-1, -1)
        self.table.setRowCount(end - start)
        for row, pair in enumerate(self.pairs[start:end]):
            for column, text in enumerate((pair[1], self.edits.get(start + row, pair[2]), self.other.get(start + row, ""))[:self.table.columnCount()]):
                item = QTableWidgetItem(text)
                if column == 1:
                    self._mark(item, start + row)
                else:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                self.table.setItem(row, column, item)
        self.table.blockSignals(blocked)
        self.table.resizeRowsToContents()
        self.table.scrollToTop()
        self._chosen()

    def _mark(self, item: QTableWidgetItem, place: int) -> None:
        edited, doubt = place in self.edits, self.doubts.get(place, "")
        font = item.font()
        font.setItalic(edited)
        item.setFont(font)
        item.setBackground(QBrush(DOUBTFUL) if doubt and not edited else QBrush())
        item.setToolTip("Ваш текст, в книге его ещё нет" if edited else doubt)

    def set_worn(self, phrases: list[tuple[str, int]]) -> None:
        """Offer the phrases that the book wears out: a choice finds them one after another."""
        menu = self.worn.menu()
        menu.clear()
        for phrase, count in phrases:
            menu.addAction(f"«{phrase}» · {count}", lambda phrase=phrase: self._find(phrase))
        self.worn.setVisible(bool(phrases))

    def _find(self, phrase: str) -> None:
        self.search.setText(phrase)
        self.find_next()

    def set_doubts(self, doubts: list[tuple[str, str, str]]) -> None:
        """Mark the paragraphs of the proofreading: the opening of the original, what is wrong and the remark for the model."""
        texts = self._words() if doubts else []
        found: dict[int, list[str]] = {}
        remarks: dict[int, list[str]] = {}
        self.rows_of = {}
        for row, (excerpt, reason, remark) in enumerate(doubts):
            wanted = _searched(excerpt)
            place = next((place for place, text in enumerate(texts) if text.startswith(wanted)), None) if wanted else None
            if place is None and wanted:
                place = next((place for place, text in enumerate(texts) if wanted in text), None)
            if place is not None:
                self.rows_of.setdefault(place, []).append(row)
            if place is not None and reason not in found.setdefault(place, []):
                found[place].append(reason)
                remarks.setdefault(place, []).append(remark)
        self.doubts = {place: "\n".join(reasons) for place, reasons in sorted(found.items())}
        self.remarks = {place: " ".join(dict.fromkeys(texts)) for place, texts in remarks.items()}
        self.next_doubt.setVisible(bool(self.doubts))
        if self.pairs:
            self._redraw()

    def find_doubt(self) -> None:
        """Go to the next paragraph with a remark of the proofreading."""
        self._find_among(list(self.doubts))

    def _find_among(self, places: list[int]) -> None:
        """Go to the next of these paragraphs, from the first one again after the last."""
        chosen = self._place() if self.table.selectedItems() else -1
        if places:
            place = next((place for place in places if place > chosen), places[0])
            self._go_to(place)
            self.found.setText(f"{places.index(place) + 1} из {len(places)}")

    def _edited(self, item: QTableWidgetItem) -> None:
        place = self.parts[self.chapter.currentIndex()][0] + item.row()
        text, before = item.text().strip(), self.pairs[place][2]
        if text and text.split() != before.split():
            self.edits[place] = text
        else:
            self.edits.pop(place, None)
        blocked = self.table.blockSignals(True)
        item.setText(self.edits.get(place, before))
        self._mark(item, place)
        self.table.blockSignals(blocked)
        self.table.resizeRowToContents(item.row())
        self._count_edits()

    def _count_edits(self) -> None:
        self.apply.setText(f"Применить правки · {len(self.edits)}")
        self.apply.setVisible(bool(self.edits))
        self.drop_edits.setVisible(bool(self.edits))

    def _drop_edits(self) -> None:
        self.edits = {}
        self._redraw()

    def _redraw(self) -> None:
        """Show the page anew after edits that were not typed into it; the reader stays where they are."""
        place, top, chosen = self._place(), self.top(), bool(self.table.selectedItems())
        self._show_part()
        if chosen:
            self._go_to(place)
        elif self.waiting is None:
            self._scroll_to(top)
        self._count_edits()

    def _can_replace(self) -> None:
        possible = bool(self.search.text().strip())
        for button in (self.replace_one, self.replace_all):
            button.setEnabled(possible)

    def _start_replacing(self) -> None:
        self.replacing.setChecked(True)
        (self.replacement if self.search.text() else self.search).setFocus()

    def _replace(self, places: Iterable[int]) -> int:
        """Put the replacement into the paragraphs as edits of the reader; says how many places have changed."""
        wanted, new, changed = self.search.text(), " ".join(self.replacement.text().split()), 0
        pattern, typed_small = _written(wanted), wanted == wanted.lower()

        def put(found: re.Match) -> str:
            return new[:1].upper() + new[1:] if typed_small and found[0][0].isupper() else new

        for place in places:
            before = self.pairs[place][2]
            text, count = pattern.subn(put, self.edits.get(place, before))
            # A word taken out leaves two spaces, and a paragraph is never emptied.
            text = " ".join(text.split()) if not new else text
            if not count or not text:
                continue
            changed += count
            if text.split() != before.split():
                self.edits[place] = text
            else:
                self.edits.pop(place, None)
        return changed

    def replace_here(self) -> None:
        if not self.pairs or not self.search.text().strip():
            return
        if self.table.selectedItems() and self._replace([self._place()]):
            self._redraw()
        self.find_next()

    def replace_everywhere(self) -> None:
        if not self.pairs or not self.search.text().strip():
            return
        changed = self._replace(range(len(self.pairs)))
        self._redraw()
        self.found.setText(f"Заменено: {changed}" if changed else "Такого слова нет")

    def rows(self) -> list[tuple[str, str, str]]:
        """The book as the table shows it."""
        return [(chapter, original, self.edits.get(place, text)) for place, (chapter, original, text) in enumerate(self.pairs)]

    def wishes(self) -> list[tuple[str, str]]:
        """The originals of the paragraphs that the reader has edited, and the new texts."""
        return [(self.phrase(place), text) for place, text in sorted(self.edits.items())]

    def restore(self, wishes: list[tuple[str, str]]) -> None:
        """Bring back the edits of this book that were left before it was closed."""
        places = {self.phrase(place): place for place in range(len(self.pairs))} if wishes else {}
        for original, text in wishes:
            if (place := places.get(original)) is not None and self.pairs[place][2] != text:
                self.edits[place] = text
        if self.edits:
            self._redraw()

    def _go_to(self, place: int) -> None:
        self.waiting = None
        part = next(number for number, (start, end) in enumerate(self.parts) if start <= place < end)
        if part != self.chapter.currentIndex():
            self.chapter.setCurrentIndex(part)
        row = place - self.parts[part][0]
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 1), QAbstractItemView.ScrollHint.PositionAtCenter)

    def _start_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def find_next(self) -> None:
        """Go to the next paragraph with the words, from the start again after the last one."""
        wanted = " ".join(self.search.text().split()).casefold().replace("ё", "е")
        if not wanted or not self.pairs:
            return
        chosen = self.table.currentRow() >= 0 and self.table.selectedItems()
        first = self._place() + (1 if chosen else 0)
        found = [place for place, (_, original, translation) in enumerate(self.pairs)
                 if any(wanted in " ".join(text.split()).casefold().replace("ё", "е")
                        for text in (original, self.edits.get(place, translation)))]
        if not found:
            self.found.setText("Не найдено")
            return
        place = next((place for place in found if place >= first), found[0])
        self._go_to(place)
        self.found.setText(f"{found.index(place) + 1} из {len(found)}")

    def show_original(self, phrase: str) -> bool:
        """Go to the first paragraph whose original has the phrase, such as the opening that the proofreading quotes."""
        wanted = _searched(phrase)
        place = next((place for place, text in enumerate(self._words()) if wanted in text), None) if wanted else None
        if place is not None:
            self._go_to(place)
        return place is not None

    def original(self) -> str:
        """What names the chosen paragraph for a fix: its original, with a number among equal ones."""
        return self.phrase(self._place()) if self.chapter.currentIndex() >= 0 and self.table.selectedItems() else ""

    def report_rows(self) -> list[int]:
        """The numbers of the rows given to ``set_doubts`` that speak of the chosen paragraph."""
        place = self._place()
        return self.rows_of.get(place, []) if place in self.doubts else []

    def remark(self) -> str:
        """What the proofreading suggests to tell the model about the chosen paragraph."""
        place = self._place()
        return self.remarks.get(place, "") if place in self.doubts else ""

    def _words(self) -> list[str]:
        """The originals as phrases are compared with them."""
        if len(self.words) != len(self.pairs):
            self.words = [_searched(original) for _, original, _ in self.pairs]
        return self.words

    def phrase(self, place: int) -> str:
        if not self.same:
            self.same = equal_numbers(self._words())
        original = " ".join(self.pairs[place][1].split())
        return f"{original} #{self.same[place]}" if self.same[place] else original
