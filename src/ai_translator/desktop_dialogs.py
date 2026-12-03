"""Sample comparison widget, glossary editor and replace confirmation for the desktop app."""

import csv
import io
import json
from bisect import bisect_right
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .pipeline import SamplePair, expand_glossary, load_glossary, parse_glossary
from .publication import validate_job_paths, write_outputs


def _confirm_replace(parent, title: str, paths: str) -> bool:
    dialog = QMessageBox(parent)
    dialog.setIcon(QMessageBox.Icon.Question)
    dialog.setWindowTitle(title)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(paths)
    dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
    dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
    try:
        return dialog.exec() == QMessageBox.StandardButton.Yes.value
    finally:
        dialog.deleteLater()


class SamplePreview(QWidget):
    EMPTY = "Запустите «Перевести пробу»."
    if QApplication is not None:
        open_term = Signal()

    def __init__(self):
        super().__init__()
        self.pairs: list[SamplePair] = []
        layout = QVBoxLayout(self)
        self.filename = QLabel(self.EMPTY)
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.filename.setWordWrap(True)
        layout.addWidget(self.filename)

        self.version_row = QWidget()
        version_layout = QHBoxLayout(self.version_row)
        version_layout.setContentsMargins(0, 0, 0, 0)
        version_layout.addWidget(QLabel("Версия перевода"))
        self.version = QComboBox()
        self.version.setAccessibleName("Версия перевода")
        self.version.addItem("Итог в файле", "translation")
        self.version.addItem("Черновик", "draft")
        self.version.addItem("Редактура", "edited")
        version_layout.addWidget(self.version, 1)
        layout.addWidget(self.version_row)

        self.review_choice = QLabel()
        self.review_choice.setTextFormat(Qt.TextFormat.PlainText)
        self.review_choice.setWordWrap(True)
        layout.addWidget(self.review_choice)

        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.setChildrenCollapsible(False)
        self.original = self._pane(columns, "Оригинал")
        self.translation = self._pane(columns, "Перевод")
        columns.setSizes([1, 1])
        layout.addWidget(columns, 1)

        navigation = QHBoxLayout()
        self.previous = QPushButton("Назад")
        self.next = QPushButton("Вперёд")
        self.position = QSpinBox()
        self.position.setAccessibleName("Номер фрагмента пробы")
        self.position.setSpecialValueText("Нет фрагментов")
        self.position.setRange(0, 0)
        navigation.addWidget(self.previous)
        navigation.addWidget(self.position, 1)
        navigation.addWidget(self.next)
        layout.addLayout(navigation)
        changes = QHBoxLayout()
        self.change_filter = QComboBox()
        self.change_filter.setAccessibleName("Вид изменений в пробе")
        self.change_filter.addItem("Редактура изменила текст", "edit")
        self.change_filter.addItem("Сверка исправила", "repair")
        self.next_change = QPushButton("К следующему изменению")
        changes.addWidget(self.change_filter, 1)
        changes.addWidget(self.next_change)
        layout.addLayout(changes)
        self.change_count = QLabel()
        self.change_count.setWordWrap(True)
        self.term = QPushButton("Открыть термин в словаре…")
        self.term.clicked.connect(self.open_term)
        layout.addWidget(self.change_count)
        layout.addWidget(self.term)
        self.change_filter.currentIndexChanged.connect(self._filter_changes)
        self.next_change.clicked.connect(self._next_change)
        self.matches = []
        self.glossary = {}
        self.spellings = []
        self.versions_enabled = False
        self.previous.clicked.connect(self.position.stepDown)
        self.next.clicked.connect(self.position.stepUp)
        self.position.valueChanged.connect(self._show_pair)
        self.version.currentIndexChanged.connect(self._show_version)
        self._show_pair(0)

    @staticmethod
    def _pane(columns, title):
        pane = QWidget()
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel(title)
        text = QPlainTextEdit(readOnly=True)
        text.setAccessibleName(title)
        layout.addWidget(label)
        layout.addWidget(text, 1)
        columns.addWidget(pane)
        return text

    def set_pairs(self, path: Path | None, pairs: list[SamplePair], glossary=None, *, versions_enabled=False) -> None:
        self.filename.setText(path.name if path is not None else self.EMPTY)
        self.filename.setToolTip(str(path) if path is not None else "")
        self.pairs = pairs
        self.glossary = glossary or {}
        self.spellings = [(term, spelling) for term, entry in self.glossary.items()
                          for spelling in (term, *(entry.get("aliases", ()) if isinstance(entry, dict) else ()))]
        self.versions_enabled = versions_enabled or any(pair.draft is not None for pair in pairs)
        self._filter_changes()
        self.position.setSuffix(f" из {len(pairs)}" if pairs else "")
        self.position.setSpecialValueText("" if pairs else "Нет фрагментов")
        self.position.setRange(1 if pairs else 0, len(pairs))
        self.position.setValue(self.position.minimum())
        self.version.setCurrentIndex(0)
        self._show_pair(self.position.value())

    def _show_pair(self, index):
        pair = self._current_pair()
        self.original.setPlainText(pair.original if pair else "")
        self.version_row.setVisible(pair is not None and pair.draft is not None)
        decision = {"draft": "Сверка выбрала черновик.", "edited": "Сверка выбрала редактуру.",
                    "repaired": "Сверка исправила текст для итоговой версии."}
        label = decision.get(pair.review_choice, "") if pair else ""
        self.review_choice.setText(label)
        self.review_choice.setVisible(bool(label))
        self.position.setEnabled(bool(self.pairs))
        self.previous.setEnabled(index > 1)
        self.next.setEnabled(index < len(self.pairs))
        self.term.setEnabled(bool(self.terms(pair)))
        self.term.setToolTip("Термины из опубликованной пробы" if self.term.isEnabled()
                             else "В этом фрагменте нет терминов из глоссария пробы.")
        self._show_version()
        self._show_change_count()

    def terms(self, pair):
        if pair is None:
            return []
        return [(term, spelling) for term, spelling in self.spellings if spelling in pair.original]

    def _filter_changes(self):
        if self.change_filter.currentData() == "edit":
            self.matches = [i for i, pair in enumerate(self.pairs, 1)
                            if pair.draft is not None and pair.draft != pair.edited]
        else:
            self.matches = [i for i, pair in enumerate(self.pairs, 1) if pair.review_choice == "repaired"]
        self.change_filter.setEnabled(self.versions_enabled and bool(self.pairs))
        self._show_change_count()

    def _show_change_count(self):
        self.next_change.setEnabled(bool(self.matches))
        if self.pairs and not self.versions_enabled:
            self.change_count.setText("Проба выполнена без литературной редактуры.")
        elif self.pairs:
            self.change_count.setText(f"Совпадений: {len(self.matches)} · фрагмент {self.position.value()} из {len(self.pairs)}")
        else:
            self.change_count.clear()

    def _next_change(self):
        index = bisect_right(self.matches, self.position.value())
        if self.matches:
            self.position.setValue(self.matches[index % len(self.matches)])
            self.version.setCurrentIndex(0)

    def _current_pair(self) -> SamplePair | None:
        index = self.position.value()
        return self.pairs[index - 1] if 1 <= index <= len(self.pairs) else None

    def _show_version(self) -> None:
        pair = self._current_pair()
        if pair is None:
            self.translation.setPlainText("")
            return
        text = getattr(pair, self.version.currentData())
        self.translation.setPlainText(pair.translation if text is None else text)


class GlossaryDialog(QDialog):
    def __init__(self, path: Path | None, parent, *, protected: list[Path] | None = None, context=None):
        super().__init__(parent)
        self.setWindowTitle("Глоссарий")
        self.resize(970, 450)
        self.path = path
        self.protected = protected or []
        self.saved_path = None
        data = load_glossary(path)
        if context:
            term, spelling, published, _ = context
            edit_term = next((key for key, entry in data.items() if
                              key == spelling or isinstance(entry, dict) and spelling in entry.get("aliases", ())),
                             term)
            data.setdefault(edit_term, published)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Оригинал", "Варианты оригинала", "Перевод", "Допустимые формы", "Проверять"])
        header = self.table.horizontalHeader()
        for column in range(4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setAccessibleName("Термины глоссария")
        for key, entry in data.items():
            if isinstance(entry, dict):
                self._add_row(key, entry["ru"], self._format_list(entry["forms"]), entry.get("strict", True),
                              aliases=self._format_list(entry.get("aliases", [])))
            else:
                self._add_row(key, entry)
        self.message = QLabel("")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Найти термин или перевод")
        self.search.setAccessibleName("Поиск в глоссарии")
        self.search.textChanged.connect(self._filter)
        self.add_term = QPushButton("Добавить строку")
        self.delete_term = QPushButton("Удалить выбранные")
        self.save = QPushButton("Сохранить…")
        cancel = QPushButton("Отмена")
        self.add_term.clicked.connect(self._new_term)
        self.delete_term.clicked.connect(self._delete_rows)
        self.save.clicked.connect(self._save)
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        for button in (self.add_term, self.delete_term, self.save, cancel):
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        guide = QLabel("Варианты оригинала и допустимые формы разделяются точкой с запятой. Флажок включает проверку форм.")
        guide.setWordWrap(True)
        layout.addWidget(guide)
        if context:
            term, spelling, published, pair = context
            expanded = expand_glossary({term: published})[spelling]
            ru = expanded["ru"] if isinstance(expanded, dict) else expanded
            forms = ", ".join(published.get("forms", ())) if isinstance(published, dict) else ""
            title = QLabel(f"Термин в пробе · {spelling} → {ru}" + (f" · формы: {forms}" if forms else ""))
            title.setTextFormat(Qt.TextFormat.PlainText)
            title.setWordWrap(True)
            layout.addWidget(title)
            excerpt = QPlainTextEdit(readOnly=True)
            excerpt.setAccessibleName("Контекст термина в опубликованной пробе")
            excerpt.setPlainText(f"{pair.original}\n\n{pair.translation}")
            excerpt.setMaximumHeight(135)
            layout.addWidget(excerpt)
            self.search.setText(edit_term)
            for row in range(self.table.rowCount()):
                if self._cell(row, 0).text() == edit_term:
                    self.table.setCurrentCell(row, 2)
                    break
        layout.addWidget(self.search)
        layout.addWidget(self.table)
        layout.addWidget(self.message)
        layout.addLayout(buttons)

    @staticmethod
    def _format_list(items):
        if not items:
            return ""
        value = io.StringIO()
        csv.writer(value, delimiter=";").writerow(items)
        return value.getvalue().removesuffix("\r\n")

    @staticmethod
    def _parse_list(value, label, term):
        rows = list(csv.reader(io.StringIO(value), delimiter=";", strict=True)) if value else [[]]
        if len(rows) != 1:
            raise ValueError(f"Поле «{label}» должно занимать одну строку для термина {term!r}.")
        return rows[0]

    def _add_row(self, term="", translation="", forms="", strict=False, *, aliases=""):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, value in enumerate((term, aliases, translation, forms)):
            self.table.setItem(row, column, QTableWidgetItem(value))
        item = QTableWidgetItem()
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
        item.setCheckState(Qt.CheckState.Checked if strict else Qt.CheckState.Unchecked)
        self.table.setItem(row, 4, item)
        self.table.setCurrentCell(row, 0)

    def _delete_rows(self):
        for row in sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def _new_term(self):
        self.search.clear()
        self._add_row()
        self.table.editItem(self.table.currentItem())

    def _filter(self, query: str):
        query = query.strip().casefold()
        self.table.clearSelection()
        for row in range(self.table.rowCount()):
            visible = any(query in self._cell(row, column).text().casefold() for column in range(4))
            self.table.setRowHidden(row, not visible)

    def _cell(self, row: int, column: int) -> "QTableWidgetItem":
        item = self.table.item(row, column)
        assert item is not None, "_add_row заполняет все ячейки строки."
        return item

    def _content(self) -> str:
        data: dict[str, object] = {}
        for row in range(self.table.rowCount()):
            term, aliases, translation, forms = (self._cell(row, column).text().strip() for column in range(4))
            strict = self._cell(row, 4).checkState() == Qt.CheckState.Checked
            if not (term or aliases or translation or forms or strict):
                continue
            if not term or not translation:
                raise ValueError(f"Укажите оригинал и перевод в строке {row + 1}.")
            if term in data:
                raise ValueError(f"Термин {term!r} встречается несколько раз.")
            if forms and not strict:
                raise ValueError(f"Включите проверку форм в строке {row + 1}.")
            if aliases or strict:
                entry: dict[str, object] = {"ru": translation, "forms": self._parse_list(forms, "Допустимые формы", term)}
                if aliases:
                    entry["aliases"] = self._parse_list(aliases, "Варианты оригинала", term)
                if not strict:
                    entry["strict"] = False
                data[term] = entry
            else:
                data[term] = translation
        return json.dumps(parse_glossary(json.dumps(data, ensure_ascii=False)), ensure_ascii=False, indent=2) + "\n"

    def _save(self):
        try:
            content = self._content()
            filename, _ = QFileDialog.getSaveFileName(
                self, "Сохранить глоссарий", str(self.path or "glossary.json"), "JSON (*.json)",
                options=QFileDialog.Option.DontConfirmOverwrite,
            )
            if not filename:
                return
            path = Path(filename)
            if not path.suffix:
                path = path.with_suffix(".json")
            if path.suffix.lower() != ".json":
                raise ValueError("Выберите обычный файл с расширением .json.")
            validate_job_paths(self.protected, None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not _confirm_replace(self, "Заменить глоссарий?", str(path)):
                return
            write_outputs([(path, lambda target: target.write_text(content, encoding="utf-8"))], force=force)
        except (ValueError, OSError, csv.Error) as exc:
            self.message.setText(f"Не удалось сохранить глоссарий. {exc}")
            return
        self.saved_path = path
        self.accept()
