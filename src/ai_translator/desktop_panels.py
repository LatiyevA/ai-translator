import codecs
import hashlib
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryFile
from typing import NamedTuple

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QObject, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QKeySequence
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLayout, QLayoutItem, QLineEdit,
    QListView, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .errors import describe
from .txt_structure import txt_number_gaps
from .proofreading import Proofreading


class Flow(QLayout):
    """Controls in a row that goes on in the next line when the window is narrow, so that they do not widen it."""

    def __init__(self) -> None:
        super().__init__()
        self.items: list[QLayoutItem] = []
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:
        self.items.append(item)

    def count(self) -> int:
        return len(self.items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, area: QRect) -> None:
        super().setGeometry(area)
        self._place(area, move=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self.items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, area: QRect, *, move: bool) -> int:
        """Put the items into lines. The height that they take."""
        gap = max(0, self.spacing())
        x, y, line = area.x(), area.y(), 0
        for item in self.items:
            if item.isEmpty():
                continue
            size = item.sizeHint()
            size.setWidth(min(size.width(), area.width()))
            if line and x + size.width() > area.x() + area.width():
                x, y, line = area.x(), y + line + gap, 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), size))
            x += size.width() + gap
            line = max(line, size.height())
        return y + line - area.y()


def _input_dialog(parent, title: str, label: str) -> QInputDialog:
    dialog = QInputDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setLabelText(label)
    # Named explicitly so the buttons stay Russian even where Qt's own translations are not installed.
    dialog.setOkButtonText("ОК")
    dialog.setCancelButtonText("Отмена")
    return dialog


def ask_text(parent, title: str, label: str, text: str = "") -> tuple[str, bool]:
    dialog = _input_dialog(parent, title, label)
    dialog.setTextValue(text)
    try:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return dialog.textValue(), accepted
    finally:
        dialog.deleteLater()


def ask_item(parent, title: str, label: str, items: list[str]) -> tuple[str, bool]:
    dialog = _input_dialog(parent, title, label)
    dialog.setComboBoxItems(items)
    dialog.setComboBoxEditable(False)
    try:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return dialog.textValue(), accepted
    finally:
        dialog.deleteLater()


def chapter_matches(entry: dict, query: str) -> bool:
    number = str(entry["number"])
    return query in entry["title"].casefold() or query in number


SIMPLIFIED = "китайская, упрощённое письмо"
TRADITIONAL = "китайская, традиционное письмо"
ENCODING_LABELS = {
    "utf-8": "UTF-8", "utf-16": "UTF-16", "utf-16-le": "UTF-16", "utf-16-be": "UTF-16",
    "utf-32": "UTF-32", "utf-32-le": "UTF-32", "utf-32-be": "UTF-32",
    "gb18030": f"GB18030 ({SIMPLIFIED})", "gbk": f"GBK ({SIMPLIFIED})", "gb2312": f"GB2312 ({SIMPLIFIED})",
    "big5": f"Big5 ({TRADITIONAL})", "cp950": f"Big5 ({TRADITIONAL})", "big5hkscs": f"Big5-HKSCS ({TRADITIONAL})",
}


def encoding_label(name: str, source: Path | None = None) -> str:
    """A codec name such as utf-8-sig or cp950 in the terms a reader knows: «UTF-8», «UTF-8 с BOM», «Big5»."""
    try:
        name = codecs.lookup(name).name
    except LookupError:
        return name
    if name == "utf-8-sig":
        try:
            with open(source, "rb") as file:  # type: ignore[arg-type]
                has_bom = file.read(3) == codecs.BOM_UTF8
        except (OSError, TypeError):
            return "UTF-8"
        return "UTF-8 с BOM" if has_bom else "UTF-8"
    return ENCODING_LABELS.get(name, name.upper())


class EnterSafeDialog(QDialog):
    """A dialog where Enter only presses the button that has focus.

    In a search box, a number field or a list Enter means "find" or "go", so it must not save, apply or add.
    """

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # QDialog would press its default button even when a button without autoDefault has focus.
            if isinstance(focused := self.focusWidget(), QAbstractButton) and focused.isEnabled():
                focused.click()
            event.accept()
            return
        super().keyPressEvent(event)


def _buttons(dialog, layout, label):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(label)
    # Named explicitly so the button stays Russian even where Qt's own translations are not installed.
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return buttons


class ChapterListModel(QAbstractListModel):
    def __init__(self, parent, checked=None):
        super().__init__(parent)
        self.rows = []
        self.checked = checked

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role):
        if index.isValid():
            label, number, tooltip = self.rows[index.row()]
            if role == Qt.ItemDataRole.DisplayRole:
                return label
            if role == Qt.ItemDataRole.UserRole:
                return number
            if role == Qt.ItemDataRole.ToolTipRole:
                return tooltip
            if role == Qt.ItemDataRole.CheckStateRole and self.checked is not None:
                return Qt.CheckState.Checked if number in self.checked else Qt.CheckState.Unchecked
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and self.checked is not None:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index, value, role):
        if not index.isValid() or role != Qt.ItemDataRole.CheckStateRole or self.checked is None:
            return False
        number = self.rows[index.row()][1]
        if Qt.CheckState(value) == Qt.CheckState.Checked:
            self.checked.add(number)
        else:
            self.checked.discard(number)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        return True

    def check_visible(self, checked):
        numbers = (number for _, number, _ in self.rows)
        if checked:
            self.checked.update(numbers)
        else:
            self.checked.difference_update(numbers)
        self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.ItemDataRole.CheckStateRole])


class ChapterPicker(EnterSafeDialog):
    def __init__(self, entries, selected, parent):
        super().__init__(parent)
        self.setWindowTitle("Главы для двуязычной пробы")
        self.resize(590, 440)
        self.entries = entries
        self.search = QLineEdit(placeholderText="Название или номер записи")
        self.search.setAccessibleName("Поиск глав")
        self.list = QListView()
        self.list.setAccessibleName("Главы, пробел меняет выбор")
        self.list.setUniformItemSizes(True)
        self.model = ChapterListModel(self.list, checked=set(selected) - {None})
        self.list.setModel(self.model)
        self.count = QLabel()
        layout = QVBoxLayout(self)
        for widget in (self.search, self.list, self.count):
            layout.addWidget(widget)
        actions = QHBoxLayout()
        self.select_visible = QPushButton("Выделить видимые", autoDefault=False)
        self.clear_visible = QPushButton("Снять видимые", autoDefault=False)
        self.select_visible.clicked.connect(lambda: self.model.check_visible(True))
        self.clear_visible.clicked.connect(lambda: self.model.check_visible(False))
        for button in (self.select_visible, self.clear_visible):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        _buttons(self, layout, "Применить")
        self.search.textChanged.connect(self._filter)
        self.model.dataChanged.connect(self._show_count)
        self._filter()

    def _filter(self):
        query = self.search.text().strip().casefold()
        rows = [(f"{entry['title']} · запись {entry['number']} · блоков {entry['units']}", entry["number"], None)
                for entry in self.entries if chapter_matches(entry, query)]
        self.model.set_rows(rows)
        self.list.setCurrentIndex(self.model.index(0, 0))
        self.select_visible.setEnabled(bool(rows))
        self.clear_visible.setEnabled(bool(rows))
        self._show_count()

    def _show_count(self):
        self.count.setText(f"Совпадений {len(self.model.rows)} · выбрано {len(self.model.checked)}")

    def selection(self):
        return tuple(entry["number"] for entry in self.entries if entry["number"] in self.model.checked)


class TxtMapEditor(EnterSafeDialog):
    PAGE_SIZE = 80

    def __init__(self, document, anchors, parent, *, source: Path | None = None, save=None):
        super().__init__(parent)
        self.setWindowTitle("Карта глав TXT")
        self.resize(680, 500)
        self.document = document
        self.anchors = dict(anchors)
        self.initial = dict(anchors)
        # save(anchors) writes the map and returns its path, or None when the user backed out of the file dialog.
        self.save = save
        self.saved_path = None
        self.line = QSpinBox()
        self.line.setRange(1, max(1, len(document.lines)))
        self.line.setAccessibleName("Номер строки исходника")
        self.line.setPrefix("Строка ")
        self.rows = QListWidget()
        self.rows.setAccessibleName("Строки исходника и ручные границы")
        self.rows.setUniformItemSizes(True)
        self.starts = QListWidget()
        self.starts.setAccessibleName("Ручные границы TXT")
        self.starts.setMaximumHeight(102)
        self.starts.setUniformItemSizes(True)
        self.add = QPushButton("Начать главу здесь…")
        self.remove = QPushButton("Снять границу")
        self.count = QLabel(f"Строк {len(document.lines)} · кодировка {encoding_label(document.encoding, source)}")
        self.count.setToolTip(f"Кодек: {document.encoding}")
        self.gaps = QLabel()
        self.gaps.setWordWrap(True)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.hide()
        self.search = QLineEdit(placeholderText="Найти в тексте")
        self.search.setAccessibleName("Поиск в тексте исходника")
        self.find_next = QPushButton("Найти далее")
        self.find_next.setAutoDefault(False)
        self.search.returnPressed.connect(self._find)
        self.find_next.clicked.connect(self._find)
        row = QHBoxLayout()
        for widget in (self.line, self.add, self.remove):
            row.addWidget(widget)
        search_row = QHBoxLayout()
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.find_next)
        layout = QVBoxLayout(self)
        guide = QLabel("Ромбом ◆ отмечены строки, с которых начинаются главы. Найдите строку, где глава пропущена, и начните её там, "
                       "а с лишней снимите границу. Карта пригодится, когда книга делится на главы неверно.")
        guide.setWordWrap(True)
        layout.addWidget(guide)
        layout.addWidget(self.count)
        layout.addWidget(self.gaps)
        layout.addLayout(search_row)
        layout.addLayout(row)
        layout.addWidget(self.rows, 1)
        layout.addWidget(self.starts)
        layout.addWidget(self.error)
        _buttons(self, layout, "Сохранить карту…")
        self.add.clicked.connect(self._add)
        self.remove.clicked.connect(self._remove)
        self.line.valueChanged.connect(self._show_line)
        self.rows.currentItemChanged.connect(self._pick_row)
        # A single click on a boundary jumps to it, as Enter and a double click do.
        self.starts.itemClicked.connect(lambda item: self.line.setValue(item.data(Qt.ItemDataRole.UserRole)))
        self.starts.itemActivated.connect(lambda item: self.line.setValue(item.data(Qt.ItemDataRole.UserRole)))
        self._show_starts()
        self._show_line(1)

    def _show_starts(self):
        self.starts.clear()
        gaps = txt_number_gaps(self.anchors)
        self.gaps.setVisible(bool(gaps))
        if gaps:
            line, before, after = gaps[0]
            self.gaps.setText(f"Скачков нумерации {len(gaps)} · первый: {before} → {after}, строка {line}. "
                              "Проверьте исходник рядом с границей.")
        for line, title in sorted(self.anchors.items()):
            item = QListWidgetItem(f"{line} · {title}", self.starts)
            item.setData(Qt.ItemDataRole.UserRole, line)
        self.starts.setVisible(bool(self.anchors))

    def _show_line(self, line):
        start = ((line - 1) // self.PAGE_SIZE) * self.PAGE_SIZE
        previous = self.rows.blockSignals(True)
        self.rows.clear()
        for number, text in enumerate(self.document.lines[start:start + self.PAGE_SIZE], start + 1):
            excerpt = text.strip()[:200] or "Пустая строка"
            title = self.anchors.get(number)
            # The heading is usually the line itself.
            boundary = "" if title is None else "◆ " if title[:200] == excerpt else f"◆ {title}  |  "
            item = QListWidgetItem(f"{number} · {boundary}{excerpt}", self.rows)
            item.setData(Qt.ItemDataRole.UserRole, number)
        self.rows.setCurrentRow(line - start - 1)
        self.rows.blockSignals(previous)
        self.add.setEnabled(bool(self.document.lines))
        self.remove.setEnabled(line in self.anchors)

    def _pick_row(self, item, _previous):
        if item is not None:
            line = item.data(Qt.ItemDataRole.UserRole)
            blocked = self.line.blockSignals(True)
            self.line.setValue(line)
            self.line.blockSignals(blocked)
            self.remove.setEnabled(line in self.anchors)

    def _add(self):
        line = self.line.value()
        default = self.anchors.get(line, self.document.lines[line - 1].strip()[:240] or f"Строка {line}")
        title, accepted = ask_text(self, "Граница главы", "Заголовок", default)
        title = title.strip()
        if accepted and title and len(title) <= 240 and title.splitlines() == [title] and "\x00" not in title:
            self.anchors[line] = title
            self._show_error("")
            self._show_starts()
            self._show_line(line)
        elif accepted:
            self._show_error("Введите заголовок в одну строку, длиной до 240 символов.")

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def accept(self):
        """Save from inside the editor, so a failed or cancelled save keeps every boundary on screen."""
        if self.save is not None:
            try:
                path = self.save(dict(self.anchors))
            except (ValueError, OSError, LookupError) as exc:
                self._show_error(f"Не удалось сохранить карту. {describe(exc)}")
                return
            if path is None:
                return
            self.saved_path = path
        super().accept()

    def reject(self):
        """Ask before throwing away boundaries: Esc, the close button and «Отмена» all end up here."""
        if self.anchors != self.initial:
            question = QMessageBox(self)
            question.setIcon(QMessageBox.Icon.Question)
            question.setWindowTitle("Карта глав TXT")
            question.setText("Закрыть без сохранения? Изменённые границы глав будут потеряны.")
            question.setStandardButtons(QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
            question.button(QMessageBox.StandardButton.Discard).setText("Закрыть без сохранения")
            question.button(QMessageBox.StandardButton.Cancel).setText("Продолжить правку")
            question.setDefaultButton(QMessageBox.StandardButton.Cancel)
            try:
                if question.exec() != QMessageBox.StandardButton.Discard.value:
                    return
            finally:
                question.deleteLater()
        super().reject()

    def _find(self):
        query = self.search.text().strip().casefold()
        lines = self.document.lines
        if not query or not lines:
            self._show_error("")
            return
        start = self.line.value()
        for offset in range(1, len(lines) + 1):
            number = (start - 1 + offset) % len(lines) + 1
            if query in lines[number - 1].casefold():
                self._show_error("")
                self.line.setValue(number)
                return
        self._show_error(f"Текст «{self.search.text().strip()}» в исходнике не найден.")

    def _remove(self):
        line = self.line.value()
        self.anchors.pop(line, None)
        self._show_starts()
        self._show_line(line)


class Doubt(NamedTuple):
    """A row of the report that a new translation of the paragraph may mend."""

    place: str
    reason: str
    translated: str
    original: str
    remark: str
    # A wrong name or gender is nearly always a slip, an unusual length only sometimes.
    sure: bool = True

    @property
    def key(self) -> str:
        """The same slip in the same text. A new translation of the paragraph is judged anew."""
        return hashlib.sha256("\0".join((self.original, self.translated, self.remark)).encode()).hexdigest()[:20]


class _RowsCopied(QObject):
    """The table itself copies one cell."""

    def eventFilter(self, table: QObject, event: QEvent) -> bool:
        if not (isinstance(table, QTableWidget) and isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress
                and event.matches(QKeySequence.StandardKey.Copy)):
            return False
        lines = []
        for row in sorted({index.row() for index in table.selectedIndexes()}):
            cells = (table.item(row, column) for column in range(table.columnCount()) if not table.isColumnHidden(column))
            lines.append("\n".join(text for cell in cells if cell is not None and (text := cell.text().strip())))
        if lines:
            QGuiApplication.clipboard().setText("\n\n".join(lines))
        return bool(lines)


def table_of_places(table: QTableWidget) -> None:
    """The place needs little room beside the texts, and the chosen rows can be copied."""
    heading = table.horizontalHeader()
    heading.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    heading.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
    heading.resizeSection(0, 140)
    table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.installEventFilter(_RowsCopied(table))


class ReportRow(NamedTuple):
    """A row of the report: the line for a file, and what the table shows of it."""

    text: str
    place: str = ""
    reason: str = ""
    translated: str = ""
    original: str = ""


class ProofreadingRows:
    """The report of a long book is kept in a file, one row on a line."""

    PAGE_SIZE = 100

    def __init__(self):
        self.file = TemporaryFile(mode="w+t", encoding="utf-8")
        self.offsets = []
        self.count = 0
        # Where the rows start that ask for a look at the text.
        self.doubts: list[int] = []
        # The kind of each such row, by its start.
        self.kinds: dict[int, str] = {}
        self.mendable: dict[str, Doubt] = {}
        self.places: dict[str, int] = {}
        # Doubts that the user has called right; they stay among all the rows.
        self.settled = 0

    def append(self, row, *, doubt=False, mendable: Doubt | None = None, settled=False, kind="", shown: ReportRow | None = None):
        if settled:
            self.settled += 1
        elif mendable is not None:
            self.mendable[row], self.places[row] = mendable, self.file.tell()
        if doubt and not settled:
            self.doubts.append(self.file.tell())
            self.kinds[self.file.tell()] = kind
        if not self.count % self.PAGE_SIZE:
            self.offsets.append(self.file.tell())
        if shown is None:
            told, _, original = row.rpartition(" · ")
            shown = ReportRow(row, told, original=original) if told else ReportRow(row, row)
        self.file.write(json.dumps(shown, ensure_ascii=False) + "\n")
        self.count += 1

    def settle(self, keys):
        """Take the doubts with these keys out of the places to look at."""
        rows = [row for row, doubt in self.mendable.items() if doubt.key in keys]
        gone = {self.places.pop(row) for row in rows}
        for row in rows:
            del self.mendable[row]
        self.doubts = [place for place in self.doubts if place not in gone]
        self.settled += len(rows)

    def of_kind(self, kind="") -> list[int]:
        """The places to look at, all or those of one kind."""
        return [place for place in self.doubts if self.kinds[place] == kind] if kind else self.doubts

    def mendable_of(self, kind="") -> list[Doubt]:
        return [doubt for row, doubt in self.mendable.items() if not kind or self.kinds.get(self.places[row]) == kind]

    def pages(self, doubts=False, kind=""):
        return -(-len(self.of_kind(kind)) // self.PAGE_SIZE) if doubts else len(self.offsets)

    def page(self, number, doubts=False, kind="") -> list[ReportRow]:
        lines = []
        if doubts:
            for offset in self.of_kind(kind)[(number - 1) * self.PAGE_SIZE:number * self.PAGE_SIZE]:
                self.file.seek(offset)
                lines.append(self.file.readline())
        elif self.offsets:
            self.file.seek(self.offsets[number - 1])
            lines = [self.file.readline() for _ in range(self.PAGE_SIZE)]
        self.file.seek(0, 2)
        return [ReportRow(*json.loads(line)) for line in lines if line]

    def write(self, target):
        """Write the line of every row to an open text file."""
        self.file.seek(0)
        for line in self.file:
            target.write(ReportRow(*json.loads(line)).text + "\n")
        self.file.seek(0, 2)

    def close(self):
        self.file.close()


REVIEW_EMPTY = "После перевода книги здесь появятся места, которые стоит проверить."


class ProofreadingView(QWidget):

    def __init__(self):
        super().__init__()
        self.summary = QLabel(REVIEW_EMPTY)
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.shown: list[ReportRow] = []
        self.rows = QTableWidget(0, 4)
        self.rows.setAccessibleName("Замечания вычитки")
        self.rows.setHorizontalHeaderLabels(("Место", "Замечание", "Перевод", "Оригинал"))
        self.rows.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rows.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rows.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.rows.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.rows.setTextElideMode(Qt.TextElideMode.ElideNone)
        table_of_places(self.rows)
        self.rows.verticalHeader().hide()
        self.page = QSpinBox()
        self.page.setAccessibleName("Страница вычитки")
        self.page.setPrefix("Страница ")
        self.only_doubts = QCheckBox("Только места, которые стоит проверить")
        self.only_doubts.setToolTip("Без строк о том, что изменила редактура и что выбрала сверка")
        layout = QVBoxLayout(self)
        self.save = QPushButton("Сохранить сводку…")
        top = Flow()
        self.kind = QComboBox()
        self.kind.setAccessibleName("Вид замечаний")
        self.kind.setToolTip("Показать и исправить списком замечания одного вида")
        self.kind.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        top.addWidget(self.only_doubts)
        top.addWidget(self.kind)
        top.addWidget(self.save)
        layout.addWidget(self.summary)
        layout.addLayout(top)
        layout.addWidget(self.rows)
        self.fix = QPushButton("Исправить абзац…")
        self.fix.setToolTip("Перевести заново абзац из выбранной строки")
        self.fix_all = QPushButton("Исправить списком…")
        self.fix_all.setToolTip("Выбрать среди мест, которые стоит проверить, и перевести их заново за один запуск")
        bottom = Flow()
        self.read = QPushButton("Показать в книге")
        self.read.setToolTip("Открыть во вкладке «Чтение» абзац из выбранной строки. То же делает двойной щелчок")
        bottom.addWidget(self.page)
        bottom.addWidget(self.read)
        bottom.addWidget(self.fix)
        bottom.addWidget(self.fix_all)
        layout.addLayout(bottom)
        self.page.valueChanged.connect(self._render)
        self.rows.cellDoubleClicked.connect(lambda: self.read.click())
        self.only_doubts.toggled.connect(self._show_pages)
        self.kind.currentIndexChanged.connect(self._show_pages)
        self.items = None
        self.fixable = True
        self.set_report(None, None)

    def set_report(self, header, rows, *, fixable: bool = True):
        """``fixable`` is False for a sample: there is no finished book yet whose paragraphs could be fixed or read."""
        self.fixable = fixable
        if self.items is not None:
            self.destroyed.disconnect(self.items.close)
            self.items.close()
        self.items = rows
        if rows is not None:
            self.destroyed.connect(rows.close)
        if header:
            unread = header["parts"] - header["checked"]
            self.summary.setText(header["message"] + (f" Без сверки: {unread}." if header["checked"] and unread else ""))
            self.summary.setToolTip(f"{header['source']}\nТекст книги: {header['revision']}\n"
                                    "Адрес места: секция книги / абзац с китайским текстом / его часть.")
        else:
            self.summary.setText(REVIEW_EMPTY)
            self.summary.setToolTip("")
        self.refresh()

    def refresh(self) -> None:
        """Show the rows again after some of the doubts were settled."""
        rows = self.items
        some = bool(rows and rows.doubts)
        blocked = self.only_doubts.blockSignals(True)
        self.only_doubts.setEnabled(some)
        self.only_doubts.setChecked(some)
        self.only_doubts.blockSignals(blocked)
        self._list_kinds()
        self.save.setEnabled(bool(rows and rows.count))
        self.fix.setEnabled(self.fixable and bool(rows and rows.count))
        self.read.setEnabled(self.fixable and bool(rows and rows.count))
        self._show_pages()

    def _list_kinds(self) -> None:
        """Offer the kinds that the report has, and keep the chosen one while it has places left."""
        amounts = Counter(self.items.kinds[place] for place in self.items.doubts) if self.items is not None else Counter()
        chosen = self.kind.currentData()
        blocked = self.kind.blockSignals(True)
        self.kind.clear()
        self.kind.addItem(f"Все виды · {amounts.total()}", "")
        for kind, name in Proofreading.ATTENTION.items():
            if amounts[kind]:
                self.kind.addItem(f"{name[0].upper()}{name[1:]} · {amounts[kind]}", kind)
        self.kind.setCurrentIndex(max(0, self.kind.findData(chosen)))
        self.kind.blockSignals(blocked)
        self.kind.setVisible(self.kind.count() > 2)

    def chosen_kind(self) -> str:
        return self.kind.currentData() or "" if self.only_doubts.isChecked() else ""

    def _show_pages(self):
        self.kind.setEnabled(self.only_doubts.isChecked())
        self.fix_all.setEnabled(self.fixable and self.items is not None and bool(self.items.mendable_of(self.chosen_kind())))
        pages = max(1, self.items.pages(self.only_doubts.isChecked(), self.chosen_kind())) if self.items is not None else 1
        self.page.setRange(1, pages)
        self.page.setSuffix(f" из {pages}")
        self.page.setEnabled(pages > 1)
        self.page.setValue(1)
        self._render(1)

    def excerpt(self) -> str:
        """The start of the original paragraph that the chosen row is about."""
        row = self._chosen()
        return row.original.strip() if row is not None else ""

    def remark(self) -> str:
        """What the report suggests to tell the model about that paragraph."""
        row = self._chosen()
        doubt = self.items.mendable.get(row.text) if row is not None and self.items is not None else None
        return doubt.remark if doubt is not None else ""

    def _chosen(self) -> ReportRow | None:
        place = self.rows.currentRow()
        return self.shown[place] if 0 <= place < len(self.shown) else None

    def _render(self, page):
        self.shown = self.items.page(page, self.only_doubts.isChecked(), self.chosen_kind()) if self.items is not None else []
        self.rows.setRowCount(len(self.shown))
        for place, row in enumerate(self.shown):
            for column, text in enumerate(row[1:]):
                self.rows.setItem(place, column, QTableWidgetItem(text))
        # A column with nothing in it takes the room of the others.
        for column in range(1, 4):
            self.rows.setColumnHidden(column, not any(row[column + 1] for row in self.shown))
        self.rows.scrollToTop()
        if self.shown:
            self.rows.setCurrentCell(0, 0)
