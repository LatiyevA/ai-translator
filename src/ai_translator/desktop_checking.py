"""The window that checks anyone's ready translation against the original, without a model."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout

from . import desktop_dialogs as dialogs
from .alone import OwnCheck
from .checking import Check, seen_places
from .desktop_panels import EnterSafeDialog
from .ebook import writer
from .desktop_waiting import awaited
from .errors import describe
from .glosses import explained
from .publication import validate_job_paths, write_outputs
from .renaming import Renames
from .together import Stopped
from .uniting import renamed, tidied, united, without_site_lines

BOOKS = "Книги и архивы с главами (*.txt *.epub *.fb2 *.fb2.zip *.docx *.doc *.rtf *.odt *.md *.html *.htm *.mhtml *.pdf *.mobi *.azw3 *.zip);;Таблица пар (*.xlsx *.csv *.tmx)"
# A longer list is read in the file.
ROWS_SHOWN = 1000


class CheckDialog(EnterSafeDialog):
    """The places where a ready translation and its original part ways, and what can be saved of the two."""

    def __init__(self, original: Path | None, translation: Path, encoding: str | None, glossary: Path | None, parent=None):
        super().__init__(parent)
        self.check = awaited(parent, "Проверка перевода…", lambda: Check(original, translation, encoding, glossary) if original is not None else OwnCheck(translation))
        self.protected = [*([original] if original else []), translation, *([glossary] if glossary else [])]
        self.translation = translation
        self.setWindowTitle(f"Проверка перевода · {translation.name}")
        self.resize(1000, 560)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.kind = QComboBox()
        self.kind.setAccessibleName("Вид замечаний")
        self.kind.currentIndexChanged.connect(self._show_kind)
        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("Места, которые стоит проверить")
        self.table.setHorizontalHeaderLabels(["Место", "Замечание", "Перевод", "Оригинал"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setColumnHidden(3, original is None)
        self.save_places, self.save_names, self.save_table = QPushButton("Сохранить список…"), QPushButton("Сохранить имена…"), QPushButton("Сохранить таблицей…")
        self.known = QPushButton("Скрыть прежние…")
        self.known.setToolTip("Выберите список, сохранённый в прошлую проверку: останутся только новые места")
        self.known.clicked.connect(self._leave_out)
        for button in (self.save_names, self.save_table):
            button.setVisible(original is not None)
        self.save_names.setToolTip("Глоссарий с именами, как их пишет этот перевод. С ним следующий том назовёт героев так же.")
        self.save_table.setToolTip("Оригинал и перевод по абзацам, для Excel или программы переводчика")
        self.save_places.clicked.connect(lambda: self._save("Сохранить список мест", ".check.txt", "Текст (*.txt);;Страница для браузера (*.html);;Excel (*.xlsx);;CSV (*.csv)", self.check.write_places))
        self.save_names.clicked.connect(self._save_names)
        self.save_table.clicked.connect(lambda: self._save("Сохранить таблицу «оригинал и перевод»", ".table.xlsx",
                                                          "Excel (*.xlsx);;CSV (*.csv);;Память переводов (*.tmx)", self.check.write_table))
        # The chapter from which the reader chose to go on.
        self.go_on_from = 0
        # Whether the doubtful places are to be translated again.
        self.mend_places = False
        self.mend = QPushButton(f"Исправить места: {self.check.mendable}…")
        self.mend.setToolTip("Модель переведёт заново абзацы, где изменился смысл или число. Остальной перевод останется как есть.")
        self.mend.setVisible(self.check.mendable > 0)
        self.mend.clicked.connect(self._mend)
        self.put_right = QPushButton("Сохранить исправленным…")
        self.put_right.setToolTip("Новый файл, где тире, кавычки и пробелы набраны по-русски, разорванные абзацы целы, строк сайта нет, а имена написаны как в остальной книге. Слова останутся прежними.")
        self.put_right.setVisible(original is None)
        self.put_right.clicked.connect(self._put_right)
        self.go_on = QPushButton()
        self.go_on.setVisible(self.check.unfinished is not None)
        if self.check.unfinished is not None:
            number, total, heading = self.check.unfinished
            self.go_on.setText(f"Перевести дальше с главы {number}…")
            self.go_on.setToolTip(f"Этот перевод кончается перед главой «{heading[:80]}», {number} из {total}. "
                                  "Готовые главы войдут в книгу как есть, а имена из них станут глоссарием, чтобы герои не сменили имён.")
        self.go_on.clicked.connect(self._go_on)
        close = QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        self.saved = QLabel()
        self.saved.setTextFormat(Qt.TextFormat.PlainText)
        self.saved.setWordWrap(True)
        bottom = QHBoxLayout()
        for button in (self.save_places, self.known, self.save_names, self.save_table, self.mend, self.go_on, self.put_right):
            bottom.addWidget(button)
        bottom.addStretch()
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.summary)
        layout.addWidget(self.kind)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.saved)
        layout.addLayout(bottom)
        self._show_found()

    def _show_found(self) -> None:
        found = self.check.found
        self.summary.setText(self.check.summary() + (f" Показаны первые {ROWS_SHOWN}, остальные есть в списке." if len(found) > ROWS_SHOWN else ""))
        self.kind.blockSignals(True)
        self.kind.clear()
        self.kind.addItem(f"Все замечания: {len(found)}", None)
        for kind, count in self.check.kinds.most_common():
            self.kind.addItem(f"{self.check.kind_names.get(kind, kind).capitalize()}: {count}", kind)
        self.kind.blockSignals(False)
        self.kind.setVisible(len(self.check.kinds) > 1)
        self.save_places.setEnabled(bool(found))
        self.known.setEnabled(bool(found) and self.check.left_out is None)
        self._show_kind()

    def _leave_out(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Список из прошлой проверки", str(self.translation.parent), "Списки мест (*.txt *.xlsx *.csv)")
        if not filename:
            return
        try:
            self.check.leave_out(seen_places(Path(filename)))
        except (ValueError, OSError) as exc:
            self.saved.setText(f"Не удалось прочитать список. {describe(exc)}")
            return
        self.saved.clear()
        self._show_found()

    def _show_kind(self) -> None:
        kind = self.kind.currentData()
        rows = [(pair, reason) for pair, own, reason in self.check.found if kind in (None, own)][:ROWS_SHOWN]
        self.table.setRowCount(len(rows))
        for row, (pair, reason) in enumerate(rows):
            for column, text in enumerate((f"{pair.chapter or 'Начало книги'}\nабзац {pair.place}", explained(reason), pair.translation[:400], pair.source[:200])):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self.table.scrollToTop()

    def _save_names(self) -> None:
        if not self.check.names:
            self.saved.setText("Имён, которые повторяются в переводе и которых нет в глоссарии, не нашлось.")
            return
        self._save("Сохранить имена из перевода", ".names.json", "Глоссарий (*.json);;Excel (*.xlsx);;CSV (*.csv)", self.check.write_names)

    def _put_right(self) -> None:
        assert isinstance(self.check, OwnCheck)
        renames, changed = Renames(self.check.renames), 0
        gone: list[str] = []

        def write(target: Path, kind: str) -> None:
            nonlocal changed, gone
            clean, gone = without_site_lines(united([self.translation]))
            book, changed = awaited(self, "Исправление перевода…", lambda: tidied(renamed(clean, renames)))
            writer(Path(f"{book.title or 'book'}{kind}"), lambda _: book)(target)

        if (path := self._save("Сохранить исправленный перевод", ".new.epub", "EPUB (*.epub);;FB2 (*.fb2);;Word (*.docx);;Текст (*.txt)", write)) is not None:
            names = ", ".join(f"«{old}» → «{new}»" for old, new in renames.pairs.items())
            self.saved.setText(f"Сохранено · {path.name}. Приведено в порядок абзацев: {changed}.{f' Убрано строк сайта: {len(gone)}.' if gone else ''}{f' Заменены имена: {names}.' if names else ''}")

    def _mend(self) -> None:
        self.mend_places = True
        self.accept()

    def _go_on(self) -> None:
        assert self.check.unfinished is not None
        self.go_on_from = self.check.unfinished[0]
        self.accept()

    def _save(self, title: str, ending: str, kinds: str, write: Callable[..., None]) -> Path | None:
        name = self.translation.name
        for suffix in (".fb2.zip", self.translation.suffix):
            name = name.removesuffix(suffix)
        filename, chosen = QFileDialog.getSaveFileName(self, title, str(self.translation.with_name(name + ending)), kinds,
                                                       options=QFileDialog.Option.DontConfirmOverwrite)
        if not filename:
            return None
        path = Path(filename)
        offered = [kind.partition("*")[2].rstrip(")") for kind in kinds.split(";;")]
        if path.suffix.lower() not in offered:
            path = path.with_name(path.name + next((kind for kind in offered if kind in chosen), offered[0]))
        try:
            validate_job_paths(self.protected, None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not dialogs._confirm_replace(self, "Заменить файл?", str(path)):
                return None
            write_outputs([(path, lambda target: write(target, kind=path.suffix.lower()))], force=force)
        except Stopped:
            self.saved.setText("Остановлено, файл не сохранён.")
            return None
        except (ValueError, OSError) as exc:
            self.saved.setText(f"Не удалось сохранить. {describe(exc)}")
            return None
        self.saved.setText(f"Сохранено · {path.name}")
        return path
