"""Sample comparison widget, glossary editor and replace confirmation for the desktop app."""

import csv
import html
import io
import json
import re
from bisect import bisect_right
from collections.abc import Callable, Container
from difflib import SequenceMatcher
from pathlib import Path
from typing import NoReturn

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTextBrowser,
    QVBoxLayout, QWidget,
)

from .desktop_panels import Doubt, EnterSafeDialog, table_of_places
from .errors import describe
from .excerpts import snippet
from .names import NameDoubt, name_doubts
from .pipeline import SamplePair, expand_glossary, load_glossary, parse_glossary
from .publication import validate_job_paths, write_outputs
from .term_table import GLOSSARY_FILTERS, table_entries, text_rows, write_glossary


def _html_text(text: str) -> str:
    return html.escape(text).replace("\n", "<br>")


def changes_html(before: str, after: str) -> tuple[str, str]:
    """Both texts as HTML with removed words struck out in the first and added words in bold in the second."""
    old, new = re.split(r"(\s+)", before), re.split(r"(\s+)", after)
    left, right = [], []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        removed, added = _html_text("".join(old[i1:i2])), _html_text("".join(new[j1:j2]))
        if tag == "equal":
            left.append(removed)
            right.append(added)
            continue
        # A change of spacing alone keeps its spacing, so words do not run together; only words are marked.
        left.append(f"<s>{removed}</s>" if removed.strip() else removed)
        right.append(f"<b><u>{added}</u></b>" if added.strip() else added)
    return "".join(left), "".join(right)


def sample_overview_html(pairs: list[SamplePair], versions: bool, earlier: dict[str, str] | None = None) -> str:
    """The whole sample as parallel columns of paragraphs, with the literary edit's changes marked."""
    headers = ["№", "Оригинал", "Черновик", "Итог в файле"] if versions else ["№", "Оригинал", "Перевод"]
    headers += ["Прошлая проба"] if earlier else []
    rows = ["<table width='100%' cellspacing='0' cellpadding='6' border='1' style='border-collapse: collapse'>",
            "<tr>" + "".join(f"<th align='left'>{header}</th>" for header in headers) + "</tr>"]
    for number, pair in enumerate(pairs, 1):
        cells = [str(number), _html_text(pair.original)]
        if versions:
            draft = pair.draft if pair.draft is not None else pair.translation
            if draft != pair.translation:
                cells.extend(changes_html(draft, pair.translation))
                cells[0] += "<br>✎"
            else:
                cells.extend((_html_text(draft), _html_text(pair.translation)))
            if pair.review_choice == "repaired":
                cells[-1] += "<br><i>Сверка исправила текст.</i>"
            elif pair.draft is not None and pair.edited is None:
                cells[-1] += "<br><i>Редактура или сверка не удалась, в файле черновик.</i>"
        else:
            cells.append(_html_text(pair.translation))
        if earlier:
            before = earlier.get(pair.original, "")
            cells.append(_html_text(before) if before != pair.translation else "<i>Без изменений.</i>")
        rows.append("<tr>" + "".join(f"<td valign='top'>{cell}</td>" for cell in cells) + "</tr>")
    rows.append("</table>")
    if versions:
        rows.insert(0, "<p>✎ — редактура изменила фрагмент: удалённое зачёркнуто, добавленное выделено.</p>")
    return "".join(rows)


def _confirm_replace(parent, title: str, paths: str) -> bool:
    return confirm(parent, title, paths, "Заменить", "Отмена")


def confirm(parent, title: str, text: str, accept: str, reject: str, *, default_accept: bool = False) -> bool:
    dialog = QMessageBox(parent)
    dialog.setIcon(QMessageBox.Icon.Question)
    dialog.setWindowTitle(title)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(text)
    dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
    # Named explicitly so the buttons stay Russian even where Qt's own translations are not installed.
    dialog.button(QMessageBox.StandardButton.Yes).setText(accept)
    dialog.button(QMessageBox.StandardButton.Cancel).setText(reject)
    dialog.setDefaultButton(QMessageBox.StandardButton.Yes if default_accept else QMessageBox.StandardButton.Cancel)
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
        self.overview = QTextBrowser()
        self.overview.setAccessibleName("Вся проба параллельными колонками")
        self.overview.setOpenLinks(False)
        self.pages = QStackedWidget()
        self.pages.addWidget(columns)
        self.pages.addWidget(self.overview)
        layout.addWidget(self.pages, 1)
        self.whole = QCheckBox("Вся проба")
        self.whole.setToolTip("Показать все фрагменты параллельными колонками с изменениями редактуры. Без флажка видно по одному абзацу, с черновиком и редактурой.")
        # A sample is read first and taken apart afterwards.
        self.whole.setChecked(True)
        self.whole.toggled.connect(self._show_mode)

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
        navigation.addWidget(self.whole)
        layout.addLayout(navigation)
        self.changes = QWidget()
        changes = QHBoxLayout(self.changes)
        changes.setContentsMargins(0, 0, 0, 0)
        self.change_filter = QComboBox()
        self.change_filter.setAccessibleName("Вид изменений в пробе")
        self.change_filter.addItem("Редактура изменила текст", "edit")
        self.change_filter.addItem("Сверка исправила", "repair")
        self.next_change = QPushButton("К следующему изменению")
        changes.addWidget(self.change_filter, 1)
        changes.addWidget(self.next_change)
        # There is nothing to compare before a sample is shown, and the empty row would make the window wider.
        self.changes.hide()
        layout.addWidget(self.changes)
        self.change_count = QLabel()
        self.change_count.setWordWrap(True)
        self.term = QPushButton("Открыть термин в словаре…")
        self.term.clicked.connect(self.open_term)
        # One row for the count and the term button keeps the window short enough for small laptop screens.
        details = QHBoxLayout()
        details.addWidget(self.change_count, 1)
        details.addWidget(self.term)
        layout.addLayout(details)
        self.change_filter.currentIndexChanged.connect(self._filter_changes)
        self.next_change.clicked.connect(self._next_change)
        self.matches = []
        # The sample shown before this one: original → translation, and what made it. ``latest`` is the last sample shown.
        self.earlier: dict[str, str] = {}
        self.earlier_label = ""
        self.latest: tuple[dict[str, str], str] = {}, ""
        self.glossary = {}
        self.spellings = []
        self.versions_enabled = False
        self.busy = False
        self._list_versions()
        self.previous.clicked.connect(self.position.stepDown)
        self.next.clicked.connect(self.position.stepUp)
        self.position.valueChanged.connect(self._show_pair)
        self.position.valueChanged.connect(self._leave_whole)
        self.version.currentIndexChanged.connect(self._show_version)
        self._show_pair(0)
        self._show_mode()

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

    def _keep_earlier(self, pairs: list[SamplePair], made_with: str) -> None:
        """Another model or style is judged beside the last sample of the same text, so that one stays at hand."""
        latest = {pair.original: pair.translation for pair in pairs}
        last, label = self.latest
        if not latest.keys() & last.keys():
            self.earlier, self.earlier_label = {}, ""
        elif any(last.get(original, translation) != translation for original, translation in latest.items()):
            self.earlier, self.earlier_label = last, label
        self.latest = latest, made_with

    def _list_versions(self) -> None:
        blocked = self.version.blockSignals(True)
        self.version.clear()
        self.version.addItem("Итог в файле", "translation")
        if self.versions_enabled:
            self.version.addItem("Черновик", "draft")
            self.version.addItem("Редактура", "edited")
        if self.earlier:
            self.version.addItem("Прошлая проба" + (f" · {self.earlier_label}" if self.earlier_label else ""), "earlier")
        self.version.blockSignals(blocked)

    def set_pairs(self, path: Path | None, pairs: list[SamplePair], glossary=None, *, versions_enabled=False, made_with="") -> None:
        if pairs:
            self._keep_earlier(pairs, made_with)
        self.filename.setText(path.name if path is not None else self.EMPTY)
        self.filename.setToolTip(str(path) if path is not None else "")
        self.pairs = pairs
        self.glossary = glossary or {}
        self.spellings = [(term, spelling) for term, entry in self.glossary.items()
                          for spelling in (term, *(entry.get("aliases", ()) if isinstance(entry, dict) else ()))]
        self.versions_enabled = versions_enabled or any(pair.draft is not None for pair in pairs)
        # Before the position moves, which shows the first pair at once.
        self._list_versions()
        self._filter_changes()
        self.changes.setVisible(self.versions_enabled)
        self.position.setSuffix(f" из {len(pairs)}" if pairs else "")
        self.position.setSpecialValueText("" if pairs else "Нет фрагментов")
        blocked = self.position.blockSignals(True)
        self.position.setRange(1 if pairs else 0, len(pairs))
        self.position.setValue(self.position.minimum())
        self.position.blockSignals(blocked)
        self._show_pair(self.position.value())
        self._show_mode()

    def _leave_whole(self) -> None:
        """Whoever goes to a paragraph wants to see that one."""
        self.whole.setChecked(False)

    def _show_mode(self) -> None:
        whole = self.whole.isChecked() and bool(self.pairs)
        self.whole.setEnabled(bool(self.pairs))
        self.pages.setCurrentIndex(int(whole))
        if whole:
            self.overview.setHtml(sample_overview_html(self.pairs, self.versions_enabled, self.earlier))
        else:
            self.overview.clear()
        pair = self._current_pair()
        self.version_row.setVisible(not whole and self._has_versions(pair))
        self.review_choice.setVisible(not whole and bool(self.review_choice.text()))

    def _show_pair(self, index):
        pair = self._current_pair()
        self.original.setPlainText(pair.original if pair else "")
        self.version_row.setVisible(self._has_versions(pair) and not self.whole.isChecked())
        decision = {"draft": "Сверка выбрала черновик.", "edited": "Сверка выбрала редактуру.",
                    "repaired": "Сверка исправила текст для итоговой версии."}
        label = decision.get(pair.review_choice, "") if pair else ""
        if pair is not None and not label and pair.draft is not None and pair.edited is None:
            label = "Редактура или сверка этого фрагмента не удалась, в файле черновик."
        self.review_choice.setText(label)
        self.review_choice.setVisible(bool(label) and not self.whole.isChecked())
        self.position.setEnabled(bool(self.pairs))
        self.previous.setEnabled(index > 1)
        self.next.setEnabled(index < len(self.pairs))
        self._show_term_button(pair)
        self._show_version()
        self._show_change_count()

    def _has_versions(self, pair: SamplePair | None) -> bool:
        return pair is not None and (pair.draft is not None or pair.original in self.earlier)

    def set_busy(self, busy: bool) -> None:
        """The glossary cannot be edited while a run is going, so the term button waits for it to finish."""
        self.busy = busy
        self._show_term_button(self._current_pair())

    def _show_term_button(self, pair) -> None:
        found = bool(self.terms(pair))
        self.term.setEnabled(found and not self.busy)
        if not found:
            self.term.setToolTip("В этом фрагменте нет терминов из глоссария пробы.")
        elif self.busy:
            self.term.setToolTip("Словарь откроется после завершения запуска.")
        else:
            self.term.setToolTip("Термины из опубликованной пробы")

    def terms(self, pair):
        if pair is None:
            return []
        return [(term, spelling) for term, spelling in self.spellings if spelling in pair.original]

    def _filter_changes(self):
        if self.change_filter.currentData() == "edit":
            self.matches = [i for i, pair in enumerate(self.pairs, 1)
                            if pair.draft is not None and pair.edited is not None and pair.draft != pair.edited]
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
            self._leave_whole()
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
        version = self.version.currentData()
        text = self.earlier.get(pair.original) if version == "earlier" else getattr(pair, version)
        self.translation.setPlainText(pair.translation if text is None else text)


# The column after the check box, so the columns before it keep their places.
NOTE, FOOTNOTE = 5, 6
# Under the table: how many places of a term are quoted and how much text around each.
PLACES_SHOWN = 2
# Names that the button «Исправить имена» and its result list.
NAMES_SHOWN = 8
PLACE_CONTEXT = 30


class DoubtsDialog(EnterSafeDialog):
    """The doubtful places of the proofreading report, where the user chooses what to translate again."""

    def __init__(self, doubts: list[Doubt], parent):
        super().__init__(parent)
        self.setWindowTitle("Исправить списком")
        self.resize(1000, 520)
        self.doubts = doubts
        # What is to be done with the marked places: "fix", "keep" as a file for later or "right" as they are.
        self.outcome = "fix"
        guide = QLabel("Отметьте места, которые нужно перевести заново. Каждый отмеченный абзац — один запрос к модели. "
                       "Текст последнего столбца можно изменить: его получит модель.")
        guide.setWordWrap(True)
        self.table = QTableWidget(len(doubts), 4)
        self.table.setHorizontalHeaderLabels(["Глава", "Замечание", "Перевод сейчас", "Что сказать модели"])
        self.table.setAccessibleName("Места, которые стоит проверить")
        self.table.setWordWrap(True)
        table_of_places(self.table)
        for row, doubt in enumerate(doubts):
            for column, text in enumerate((doubt.place, doubt.reason, doubt.translated or doubt.original, doubt.remark)):
                item = QTableWidgetItem(text)
                item.setToolTip(doubt.original)
                if column < 3:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, column, item)
            self._box(row).setCheckState(Qt.CheckState.Checked if doubt.sure else Qt.CheckState.Unchecked)
        self.all = QCheckBox("Отметить все")
        self.save = QPushButton("Сохранить список…")
        self.fix = QPushButton()
        self.right = QPushButton("Здесь всё верно")
        self.right.setToolTip("Больше не показывать отмеченные места, пока их перевод не изменится")
        cancel = QPushButton("Отмена")
        self.all.toggled.connect(self._mark_all)
        self.save.clicked.connect(lambda: self._finish("keep"))
        self.right.clicked.connect(lambda: self._finish("right"))
        self.fix.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.table.itemChanged.connect(self._count)
        bottom = QHBoxLayout()
        bottom.addWidget(self.all, 1)
        for button in (self.fix, self.right, self.save, cancel):
            bottom.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(guide)
        layout.addWidget(self.table)
        layout.addLayout(bottom)
        self._count()

    def _box(self, row: int) -> "QTableWidgetItem":
        item = self.table.item(row, 0)
        assert item is not None, "Таблица заполнена при открытии."
        return item

    def _marked(self) -> list[int]:
        return [row for row in range(self.table.rowCount()) if self._box(row).checkState() == Qt.CheckState.Checked]

    def _mark_all(self, on: bool) -> None:
        blocked = self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            self._box(row).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.table.blockSignals(blocked)
        self.table.viewport().update()
        self._count()

    def _count(self, *_changed) -> None:
        # Several rows about one paragraph are one request.
        marked = self._marked()
        amount = len({self.doubts[row].original for row in marked})
        self.fix.setText(f"Перевести заново ({amount})")
        for button in (self.fix, self.right, self.save):
            button.setEnabled(bool(marked))
        blocked = self.all.blockSignals(True)
        self.all.setChecked(len(marked) == self.table.rowCount())
        self.all.blockSignals(blocked)

    def _finish(self, outcome: str) -> None:
        self.outcome = outcome
        self.accept()

    def keys(self) -> set[str]:
        return {self.doubts[row].key for row in self._marked()}

    def chosen(self) -> list[tuple[str, str, str]]:
        """What ``write_doubts`` takes: the marked rows with the remarks as the user left them."""
        rows = []
        for row in self._marked():
            doubt, remark = self.doubts[row], self.table.item(row, 3)
            assert remark is not None, "Таблица заполнена при открытии."
            reason = " · ".join(filter(None, (doubt.place, doubt.reason)))
            rows.append((f"{reason}\n{doubt.translated}", doubt.original, remark.text().strip()))
        return rows


def term_places(paragraphs: list[str], spellings: list[str]) -> str:
    """«李梅 · в книге 34 раза · …李梅走了…»: the count over all spellings and the first two places."""
    # The longest spelling wins, so 李梅花 beside its short form 李梅 counts once.
    pattern = re.compile("|".join(map(re.escape, sorted(set(spellings), key=lambda spelling: (-len(spelling), spelling)))))
    count = 0
    shown: list[str] = []
    for paragraph in paragraphs:
        found = [match.span() for match in pattern.finditer(paragraph)]
        count += len(found)
        if found and len(shown) < PLACES_SHOWN:
            shown.append(snippet(paragraph, *found[0], PLACE_CONTEXT))
    if not count:
        return f"{spellings[0]} · в этой книге не встречается"
    return "\n".join((f"{spellings[0]} · упоминаний в книге: {count}", *shown))


class GlossaryDialog(EnterSafeDialog):
    def __init__(self, path: Path | None, parent, *, protected: list[Path] | None = None, context=None,
                 suggestions: dict | None = None, suggested_path: Path | None = None,
                 book: Callable[[], list[str]] | None = None, tables: bool = True):
        """``book`` gives the paragraphs of the original, read when a term is first looked at. ``tables``: XLSX and CSV may be saved too."""
        super().__init__(parent)
        self.book = book
        self.paragraphs: list[str] | None = None
        self.setWindowTitle("Глоссарий")
        self.resize(970, 450)
        self.path = path
        self.protected = protected or []
        # The names of a series are kept only in JSON.
        self.kinds = GLOSSARY_FILTERS if tables else {"JSON (*.json)": ".json"}
        self.saved_path = None
        self.suggested_path = suggested_path
        try:
            data = load_glossary(path)
        except FileNotFoundError:
            # A name typed for a glossary that does not exist yet: start empty and offer to save it there.
            if path is None or not path.parent.is_dir():
                raise
            data = {}
        if context:
            term, spelling, published, _ = context
            # The sample may name the term by any of its spellings; the file's entry that shares one of them is the
            # entry to edit, so no second row with the same spelling is added.
            wanted = {spelling} | self._spellings(term, published)
            edit_term = next((key for key, entry in data.items() if self._spellings(key, entry) & wanted), term)
            data.setdefault(edit_term, published)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Оригинал", "Варианты оригинала", "Перевод", "Допустимые формы", "Проверять",
                                              "Пояснение для модели", "Сноска для читателя"])
        header = self.table.horizontalHeader()
        for column in (*range(4), NOTE, FOOTNOTE):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setAccessibleName("Термины глоссария")
        for key, entry in data.items():
            self._add_entry(key, entry)
        self.message = QLabel("")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.places = QLabel("")
        self.places.setTextFormat(Qt.TextFormat.PlainText)
        self.places.setWordWrap(True)
        self.places.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.places.setAccessibleName("Термин в книге")
        self.places.setVisible(book is not None)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Найти термин или перевод")
        self.search.setAccessibleName("Поиск в глоссарии")
        self.search.textChanged.connect(self._filter)
        self.add_term = QPushButton("Добавить строку")
        self.paste_terms = QPushButton("Вставить из буфера")
        self.paste_terms.setToolTip("Строки таблицы из Excel или текста: термин, перевод и, если есть, пояснение.")
        self.paste_terms.clicked.connect(self._paste)
        self.repair_names = QPushButton()
        self.repair_names.clicked.connect(self._repair_names)
        self.delete_term = QPushButton("Удалить выбранные")
        self.save = QPushButton("Сохранить…")
        cancel = QPushButton("Отмена")
        # A term already in the file under another spelling, such as an alias, would make the file unsavable.
        taken = set(expand_glossary(data))
        self.suggestions = {term: entry for term, entry in (suggestions or {}).items()
                            if not self._spellings(term, entry) & taken}
        self.add_found = QPushButton(f"Добавить найденные термины ({len(self.suggestions)})")
        self.add_found.setToolTip("Термины, которые собрал автосбор глоссария в последних запусках этой книги.")
        self.add_found.setVisible(bool(self.suggestions))
        self.add_found.clicked.connect(self._add_suggestions)
        self.add_term.clicked.connect(self._new_term)
        self.delete_term.clicked.connect(self._delete_rows)
        self.save.clicked.connect(self._save)
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        for button in (self.add_found, self.add_term, self.paste_terms, self.repair_names, self.delete_term, self.save, cancel):
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        guide = QLabel("Варианты оригинала и допустимые формы разделяются точкой с запятой. Флажок включает проверку форм. "
                       "Пояснение помогает модели выбрать род и тон: «девушка, говорит язвительно». Сноску увидит читатель, если включены сноски.")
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
        self.empty = QLabel("Терминов пока нет. Добавьте строку, вставьте таблицу из Excel или закройте окно: при переводе термины соберутся сами, "
                            "если включён автосбор.")
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty)
        layout.addWidget(self.places)
        layout.addWidget(self.message)
        layout.addLayout(buttons)
        self._offer_repair()
        self._show_emptiness()
        self.table.model().rowsInserted.connect(self._show_emptiness)
        self.table.model().rowsRemoved.connect(self._show_emptiness)
        self.initial = self._snapshot()
        self.table.itemSelectionChanged.connect(self._show_places)

    def _show_emptiness(self) -> None:
        self.empty.setVisible(self.table.rowCount() == 0)

    def _show_places(self) -> None:
        """How often the original has the term of the current row, and the first lines that hold it."""
        row = self.table.currentRow()
        if self.book is None or row < 0 or not (term := self._cell(row, 0).text().strip()):
            self.places.clear()
            return
        if self.paragraphs is None:
            self.paragraphs = self.book()
        if not self.paragraphs:
            self.places.hide()
            return
        spellings = [term, *(alias.strip() for alias in self._cell(row, 1).text().split(";") if alias.strip())]
        self.places.setText(term_places(self.paragraphs, spellings))

    def _add_entry(self, key, entry):
        if isinstance(entry, dict):
            self._add_row(key, entry["ru"], self._format_list(entry.get("forms", [])), entry.get("strict", True),
                          aliases=self._format_list(entry.get("aliases", [])), note=str(entry.get("note", "")),
                          footnote=str(entry.get("footnote", "")))
        else:
            self._add_row(key, entry)

    @staticmethod
    def _spellings(term, entry) -> set:
        aliases = entry.get("aliases", []) if isinstance(entry, dict) else []
        return {term, *(alias for alias in aliases if isinstance(alias, str))} if isinstance(aliases, list) else {term}

    def _names(self, approved: Container[str] = ()) -> list[NameDoubt]:
        rows = range(self.table.rowCount())
        return name_doubts({self._cell(row, 0).text().strip(): self._cell(row, 2).text().strip() for row in rows}, approved)

    def _english_names(self) -> dict[tuple[str, str], str]:
        """The term and its translation → the usual spelling. A row with forms of its own is left to the user."""
        own = {self._cell(row, 0).text().strip() for row in range(self.table.rowCount()) if self._cell(row, 3).text().strip()}
        return {doubt.first: doubt.second[1] for doubt in self._names() if doubt.misspelled and doubt.first[0] not in own}

    def _offer_repair(self) -> None:
        """A button for the names in an English spelling. The user may have meant them, so nothing changes by itself."""
        found = self._english_names()
        self.repair_names.setVisible(bool(found))
        self.repair_names.setText(f"Исправить имена ({len(found)})")
        self.repair_names.setToolTip("Записать по системе Палладия, как принято в русских книгах. Если книга уже переведена, пакеты с этими "
                                     "именами будут запрошены заново; без запросов имя меняет действие «Заменить имя».\n" + "\n".join(
            f"{term}: «{written}» → «{usual}»" for (term, written), usual in list(found.items())[:NAMES_SHOWN])
            + ("\n…" if len(found) > NAMES_SHOWN else ""))

    def _repair_names(self) -> None:
        usual = self._english_names()
        for row in range(self.table.rowCount()):
            name = usual.get((self._cell(row, 0).text().strip(), self._cell(row, 2).text().strip()))
            if name is not None:
                self._cell(row, 2).setText(name)
        shown = "; ".join(f"«{written}» → «{name}»" for (_, written), name in list(usual.items())[:NAMES_SHOWN])
        more = f" и ещё {len(usual) - NAMES_SHOWN}" if len(usual) > NAMES_SHOWN else ""
        self.message.setText(f"Исправлено имён: {len(usual)}. {shown}{more}." if usual else "Имён в английской записи больше нет.")
        self._offer_repair()

    def _add_suggestions(self):
        suggestions, self.suggestions = self.suggestions, {}
        self.add_found.hide()
        self._add_terms(suggestions)

    def _paste(self):
        """Add the terms copied from a spreadsheet, a chat or a JSON; a term that is here already stays as it is."""
        text = QApplication.clipboard().text().strip()
        if not text:
            self.message.setText("В буфере обмена нет текста. Скопируйте строки таблицы: термин и перевод.")
            return
        try:
            self._add_terms(parse_glossary(text) if text.startswith("{") else table_entries(text_rows(text)))
        except (ValueError, RecursionError) as exc:
            self.message.setText(f"Не удалось вставить термины. {describe(exc)}")

    def _add_terms(self, terms: dict) -> None:
        self.search.clear()
        present = set()
        for row in range(self.table.rowCount()):
            present.add(self._cell(row, 0).text().strip())
            present.update(alias.strip() for alias in self._cell(row, 1).text().split(";") if alias.strip())
        added, found = 0, set()
        for term, entry in terms.items():
            if (not self._spellings(term, entry) & present
                    and (isinstance(entry, str) or isinstance(entry, dict) and isinstance(entry.get("ru"), str))):
                self._add_entry(term, entry)
                present |= self._spellings(term, entry)
                found.add(term)
                added += 1
        doubts = self._names(present - found)
        self._offer_repair()
        shown = "; ".join(map(str, doubts[:PLACES_SHOWN])) + (f" и ещё {len(doubts) - PLACES_SHOWN}" if len(doubts) > PLACES_SHOWN else "")
        kept = f" Уже были в глоссарии и остались прежними: {len(terms) - added}." if len(terms) > added else ""
        self.message.setText(f"Добавлено терминов: {added}.{kept} Проверьте переводы и сохраните глоссарий."
                             + (f"\nПохоже на ошибку в именах: {shown}." if doubts else ""))

    def _snapshot(self):
        return tuple(
            (*(self._cell(row, column).text() for column in range(4)), self._cell(row, 4).checkState() == Qt.CheckState.Checked,
             self._cell(row, NOTE).text(), self._cell(row, FOOTNOTE).text())
            for row in range(self.table.rowCount())
        )

    def reject(self):
        """Ask before throwing away edits: Esc, the window's close button and «Отмена» all end up here."""
        if self.saved_path is None and self._snapshot() != self.initial:
            question = QMessageBox(self)
            question.setIcon(QMessageBox.Icon.Question)
            question.setWindowTitle("Глоссарий")
            question.setText("Закрыть без сохранения? Изменения в глоссарии будут потеряны.")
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

    @staticmethod
    def _format_list(items):
        if not items:
            return ""
        value = io.StringIO()
        csv.writer(value, delimiter=";").writerow(items)
        return value.getvalue().removesuffix("\r\n")

    @staticmethod
    def _parse_list(value, label, term):
        try:
            rows = list(csv.reader(io.StringIO(value), delimiter=";", strict=True)) if value else [[]]
        except csv.Error:
            raise ValueError(f"В поле «{label}» для термина {term!r} нарушены кавычки. Заключайте в кавычки "
                             "весь вариант целиком, а кавычку внутри него удваивайте.") from None
        if len(rows) != 1:
            raise ValueError(f"Поле «{label}» должно занимать одну строку для термина {term!r}.")
        # A semicolon at the end, or two in a row, leaves an empty variant that only the separator made.
        return [item for item in rows[0] if item.strip()]

    def _add_row(self, term="", translation="", forms="", strict=False, *, aliases="", note="", footnote=""):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, value in enumerate((term, aliases, translation, forms)):
            self.table.setItem(row, column, QTableWidgetItem(value))
        item = QTableWidgetItem()
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
        item.setCheckState(Qt.CheckState.Checked if strict else Qt.CheckState.Unchecked)
        self.table.setItem(row, 4, item)
        self.table.setItem(row, NOTE, QTableWidgetItem(note))
        self.table.setItem(row, FOOTNOTE, QTableWidgetItem(footnote))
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
            visible = any(query in self._cell(row, column).text().casefold() for column in (*range(4), NOTE, FOOTNOTE))
            self.table.setRowHidden(row, not visible)

    def _cell(self, row: int, column: int) -> "QTableWidgetItem":
        item = self.table.item(row, column)
        assert item is not None, "_add_row заполняет все ячейки строки."
        return item

    def _show_row(self, row: int) -> None:
        # The row named in an error may be hidden by the search; show the whole table and point at it.
        if self.search.text():
            self.search.clear()
        self.table.setCurrentCell(row, 0)
        self.table.scrollToItem(self._cell(row, 0))

    def _content(self) -> str:
        data: dict[str, object] = {}
        rows: dict[str, int] = {}

        def fail(row: int, message: str) -> NoReturn:
            self._show_row(row)
            raise ValueError(message)

        for row in range(self.table.rowCount()):
            term, aliases, translation, forms = (self._cell(row, column).text().strip() for column in range(4))
            strict = self._cell(row, 4).checkState() == Qt.CheckState.Checked
            note, footnote = self._cell(row, NOTE).text().strip(), self._cell(row, FOOTNOTE).text().strip()
            if not (term or aliases or translation or forms or strict or note or footnote):
                continue
            if not term or not translation:
                fail(row, f"Укажите оригинал и перевод в строке {row + 1}.")
            if term in data:
                fail(row, f"Термин {term!r} встречается несколько раз: в строках {rows[term] + 1} и {row + 1}.")
            if forms and not strict:
                fail(row, f"Включите проверку форм в строке {row + 1}.")
            rows[term] = row
            if aliases or strict or note or footnote:
                entry: dict[str, object] = {"ru": translation, "forms": self._parse_list(forms, "Допустимые формы", term)}
                if variants := self._parse_list(aliases, "Варианты оригинала", term):
                    entry["aliases"] = variants
                if not strict:
                    entry["strict"] = False
                if note:
                    entry["note"] = note
                if footnote:
                    entry["footnote"] = footnote
                data[term] = entry
            else:
                data[term] = translation
        return json.dumps(parse_glossary(json.dumps(data, ensure_ascii=False)), ensure_ascii=False, indent=2) + "\n"

    def _target(self) -> Path:
        """Where the glossary is offered to be saved: a table may have columns of its own, so the terms go to a JSON beside it."""
        path = self.path or self.suggested_path or Path("glossary.json")
        return path if path.suffix.lower() == ".json" else path.with_suffix(".json")

    def _save(self):
        try:
            content = self._content()
            filename, chosen = QFileDialog.getSaveFileName(
                self, "Сохранить глоссарий", str(self._target()), ";;".join(self.kinds),
                options=QFileDialog.Option.DontConfirmOverwrite,
            )
            if not filename:
                return
            path = Path(filename)
            if not path.suffix:
                path = path.with_suffix(self.kinds.get(chosen, ".json"))
            kind = path.suffix.lower()
            if kind not in self.kinds.values():
                raise ValueError(f"Выберите обычный файл с расширением {' или '.join(self.kinds.values())}.")
            validate_job_paths(self.protected, None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not _confirm_replace(self, "Заменить глоссарий?", str(path)):
                return
            write_outputs([(path, lambda target: write_glossary(target, json.loads(content), kind))], force=force)
        except (ValueError, OSError, csv.Error) as exc:
            self.message.setText(f"Не удалось сохранить глоссарий. {describe(exc)}")
            return
        self.saved_path = path
        self.accept()
