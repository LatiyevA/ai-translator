"""Native desktop frontend for the shared CLI translation pipeline."""

import argparse
import codecs
import csv
import json
import os
import re
import signal
import sqlite3
import sys
import zipfile
import zlib
from contextlib import suppress
from datetime import datetime
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from .checking import other_translation
from .cli_messages import russian_argparse
from .config import MAX_CONTEXT_CHARS, MAX_PARALLEL, MAX_TIMEOUT, STAGES, STYLES, ModelSettingError, Settings, load_config, parse_config, parse_prices
from .console import configure_output
from .desktop_checking import BOOKS, CheckDialog
from .desktop_waiting import awaited
from .ebook import Novel
from .together import Stopped
from .errors import describe
from .fixes import Wish, saved_fixes, saved_renames, write_doubts, write_list, write_wishes
from .formats import ANCHOR, chapter_revision, read_book, unsupported_format
from .markup import HAN
from .txt_reading import StaleTxtMap, read_txt_document
from .txt_structure import txt_auto_titles
from .joining import is_archive, join_archive, join_folder, joined_name, whole_books
from .webpage import PAGE_SUFFIXES
from .pace import Pace
from .pairs import TABLES, read_pairs, write_pairs
from .term_table import GLOSSARY_FILES, GLOSSARY_FILTERS
from .renaming import Renames, parse_rename
from .paths import BOOK_FORMATS, book_suffix, default_output, output_suffixes
from .posix_job import SUPERVISOR_FLAG
from .pipeline import (
    STAGE_NAMES, SamplePair, default_state_path, expand_glossary, finish_interrupted_write, load_glossary, open_state_readonly,
    read_request_budget, state_for_reading,
)
from .prices import PAID_PROVIDERS, Price
from .publication import validate_job_paths, write_outputs
from .uniting import chapters_in, files_of, in_order, names_apart, renamed, tidied, unite, volumes, without_original, without_site_lines
from .windows_job import taskkill_command

try:
    from PySide6.QtCore import (
        QByteArray, QEvent, QLibraryInfo, QLocale, QProcess, QProcessEnvironment, QSettings, QTimer, QTranslator, Qt,
        QUrl,
    )
    from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut, QTextCursor
    from PySide6.QtWidgets import (
        QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
        QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
        QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox, QSplitter, QStyle, QTabWidget, QToolButton,
        QVBoxLayout, QWidget,
    )
    from . import desktop_dialogs as dialogs
    from .desktop_dialogs import GlossaryDialog, SamplePreview
    from .desktop_dialogs import _confirm_replace as _confirm_replace  # re-exported for callers and tests
    from .desktop_dialogs import confirm
    from .desktop_form import SectionForm
    from .desktop_panels import ChapterListModel, ChapterPicker, Doubt, ProofreadingRows, ProofreadingView, ReportRow, TxtMapEditor, ask_item, chapter_matches
    from .desktop_reading import ReadingView
except ModuleNotFoundError as exc:
    if exc.name not in {"PySide6", "shiboken6"}:
        raise
    QApplication = None  # type: ignore[misc, assignment]
    QMainWindow = object  # type: ignore[misc, assignment]
    QDialog = object  # type: ignore[misc, assignment]
    QWidget = object  # type: ignore[misc, assignment]
    QT_ERROR = ("Установите зависимости десктопного приложения. В репозитории выполните uv sync --extra desktop. "
                "При установке из wheel добавьте к имени пакета [desktop].")
except ImportError as exc:
    QApplication = None  # type: ignore[misc, assignment]
    QMainWindow = object  # type: ignore[misc, assignment]
    QDialog = object  # type: ignore[misc, assignment]
    QWidget = object  # type: ignore[misc, assignment]
    QT_ERROR = f"Не удалось загрузить системные библиотеки Qt. {describe(exc)}"
    if "libEGL.so.1" in str(exc) and sys.platform.startswith("linux"):
        QT_ERROR += "\nНа Ubuntu 24.04 установите пакет libegl1: sudo apt install libegl1."

HISTORY_LIMIT = 20
# What tells the volumes of a series apart in the names of their files.
_VOLUME = re.compile(r"[0-9]+|[IVX]+(?![A-Za-z])|[一二三四五六七八九十上中下]")
# The books of the queue that the window names.
QUEUE_SHOWN = 3
SETTLED_LIMIT = 10_000
# The books whose page in the tab «Чтение» is remembered.
READING_PLACES = 50
# Fewer Chinese characters than this are a name rather than a text to translate.
PASTED_LEAST = 20
PASTED_NAME = 40
# A few badly set paragraphs are not worth a question.
UNTIDY = 5
# A book that a reader opens slowly, and the chapters in a file of it.
MANY_CHAPTERS, CHAPTERS_APART = 500, 200
PLAN_EMPTY = "Нажмите «Оценить запросы»."
# Shown in the empty log until the first run writes into it.
FIRST_STEPS = """С чего начать

1. Выберите книгу или перетащите её в окно: TXT, EPUB, FB2, Word, PDF, Kindle или папку с главами. Скопированный китайский текст вставьте прямо в поле «Исходная книга».
2. Нажмите «Проверить вход», чтобы убедиться, что провайдер отвечает.
3. Выберите действие «Перевести пробу» и посмотрите, нравится ли стиль. Ответы остаются в кеше, и перевод книги с теми же настройками берёт оттуда всё, что подходит.
4. Нажмите «Оценить запросы», чтобы увидеть размер работы. Если запросов больше, чем в поле «Лимит запросов на запуск», увеличьте лимит.
5. Переведите книгу. Работу можно остановить и продолжить в любой момент: готовое не переводится заново."""
PLAN_STALE = "Оценка устарела. Нажмите «Оценить запросы» снова."
# The worker's messages name its command-line options; the window names its own fields instead.
WINDOW_WORDS = (
    ("параметром --encoding, например --encoding=", "в поле «Кодировка TXT», например "),
    ("параметром --encoding", "в поле «Кодировка TXT»"),
    ("--start-batch вне диапазона", "«Первый пакет пробы» вне диапазона"),
    ("Запустите команду снова", "Запустите снова"),
    ("Уменьшите batch_chars в профиле", "Уменьшите «Символов в пакете»"),
    ("параметром --state", "в поле «Файл кеша»"),
    ("добавьте --skip-site-lines", "отметьте «Убрать вставки сайта»"),
    ("Исправить их можно в файле --save-glossary и передать его через --glossary",
     "Чтобы исправить их, укажите файл в поле «Сохранить глоссарий», а после запуска откройте его кнопкой «Редактировать глоссарий…»"),
    ("В готовой книге имя без новых запросов меняет --rename ", "В готовой книге имя без новых запросов меняет действие «Заменить имя»: "),
    ("принятое написание без новых запросов ставит --rename ", "принятое написание без новых запросов ставит действие «Заменить имя»: "),
    (" --rename \"", " и \""),
    ("в поле note глоссария", "в столбце «Пояснение для модели» глоссария"),
    ("--series ждёт путь", "Поле «Имена серии» ждёт путь"),
    ("первых глав, --until-chapter ", "первых глав, поле «По главу»: "),
    (": таблица [prices] в docs/providers.md", " и загрузите его, или уберите предел цены"),
    ("положите в папку: в одну книгу их соберёт команда ai-translator join", "перетащите в окно: из них соберётся одна книга"),
    ("превратит в книгу TXT команда ai-translator join", "перетащите в окно: из него получится книга TXT"),
    ("Книгу Kindle превратит в TXT команда ai-translator join", "Книгу Kindle перетащите в окно: из неё получится книга TXT"),
    ("PDF с текстом превратит в TXT команда ai-translator join", "PDF с текстом перетащите в окно: из него получится книга TXT"),
    ("Архив с главами TXT или HTML соберёт в одну книгу команда ai-translator join", "Архив с главами TXT или HTML перетащите в окно: из него соберётся одна книга"),
    ("соберёт в одну книгу команда ai-translator join", "соберутся в одну книгу, если перетащить папку в окно"),
    (" параметром --unfix", " в действии «Исправить абзац»"),
    (", с параметром --no-auto-glossary", ": снимите флажок «Собирать термины автоматически»"),
)
_BESIDE_COMMANDS = re.compile("Проверить этот перевод без модели: check .*", re.DOTALL)
BUDGET_FIELDS = {"--max-calls": "Лимит запросов на запуск", "--max-cost": "Предел цены запуска, $", "--max-total-calls": "Общий лимит запросов"}


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def window_words(message: str) -> str:
    for command_line, window in WINDOW_WORDS:
        message = message.replace(command_line, window)
    return _BESIDE_COMMANDS.sub("Во вкладке «Чтение» этот перевод проверит кнопка «Проверить чужой перевод…», а без китайского его сохранит «Соединить готовые книги…».", message)
PREVIOUS_BOOK_RUNNING = "Завершается запуск для предыдущей книги."

OPERATIONS = {"translate": "Перевести", "sample": "Перевести пробу", "glossary": "Собрать глоссарий",
              "partial": "Сохранить готовую часть", "fix": "Исправить абзац", "rename": "Заменить имя"}
# The actions that write the book itself.
BOOK_ACTIONS = ("translate", "partial", "fix", "rename")
# The table of paragraphs that a run leaves for the tab «Чтение».
PAIRS_NAME = "pairs.csv"
# The actions on a translation that the cache holds already.
CACHED_ACTIONS = ("partial", "fix", "rename")
PROVIDERS = {
    "codex": "ChatGPT через Codex",
    "claude-code": "Claude Code",
    "openai-api": "OpenAI API",
    "antigravity": "Google через Antigravity",
    "anthropic-api": "Claude API",
}
FORMATS = "Книги (*.txt *.epub *.fb2 *.fb2.zip);;Главы: архив или страницы (*.zip *.html *.htm *.mhtml *.docx *.doc *.rtf *.odt *.md);;Книги PDF и Kindle (*.pdf *.mobi *.azw3 *.azw *.prc)"
BOOK_SUFFIXES = {".txt", ".epub", ".fb2"}


def _wants_text(path: Path) -> bool:
    """A document, a folder or an archive, which is translated by the TXT made of it."""
    return path.is_dir() or path.is_file() and (path.suffix.lower() in PAGE_SUFFIXES or is_archive(path))


def is_book(path: Path) -> bool:
    """A book the worker can read, by name: TXT, EPUB, FB2 or a zipped FB2 (book.fb2.zip)."""
    name = path.name.lower()
    return path.suffix.lower() in BOOK_SUFFIXES or name.endswith(".fb2.zip")
MONTHS = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
DEFAULT_TIMEOUT = 300
WORKER_FLAG = "--worker"
_TRANSLATORS: list = []
STAGE_LABELS = ("Глоссарий", "Перевод", "Редактура", "Сверка")
EXTRA_MODELS = {
    "codex": ("gpt-6.2-astra", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-luna"),
    "claude-code": ("opus",),
    "openai-api": ("gpt-6.2-astra", "gpt-6.1-sol"),
    "antigravity": ("gemini-4-argon",),
    "anthropic-api": ("claude-opus-5-6", "claude-fable-5-2", "claude-sonnet-5-6", "claude-haiku-5-5"),
}
EFFORT_OPTIONS = {
    "codex": ("low", "medium", "high", "xhigh", "max", "ultra"),
    "claude-code": ("low", "medium", "high", "xhigh", "max", "ultracode"),
    "openai-api": ("none", "minimal", "low", "medium", "high", "xhigh", "max"),
    "antigravity": ("low", "medium", "high", "xhigh", "max"),
    "anthropic-api": ("low", "medium", "high", "xhigh", "max"),
}
AUTO_EFFORT = "Авто"


def _set_combo_value(combo, value: str) -> None:
    index = combo.findText(value)
    combo.setCurrentIndex(index)
    if index < 0:
        combo.setEditText(value)


def config_text(provider: str, values: dict) -> str:
    rows = [f"provider = {json.dumps(provider)}"]
    for key in ("fandom", "style", "batch_chars", "timeout", "parallel"):
        rows.append(f"{key} = {json.dumps(values[key], ensure_ascii=False)}")
    # The context lengths are written only when they differ from the defaults, to keep profiles short.
    for key, default in (("preceding_chars", 700), ("following_chars", 400)):
        if values.get(key, default) != default:
            rows.append(f"{key} = {json.dumps(values[key])}")
    if values.get("character_notes"):
        rows.append("character_notes = true")
    if values.get("skip_site_lines"):
        rows.append("skip_site_lines = true")
    for name, price in values.get("prices", {}).items():
        rows.extend(("", f"[prices.{json.dumps(name, ensure_ascii=False)}]", *(f"{key} = {value}" for key, value in vars(price).items())))
    for stage, (model, effort) in zip(STAGES, values["models"]):
        rows.extend(("", f"[{stage}]", f"model = {json.dumps(model, ensure_ascii=False)}",
                     f"reasoning = {json.dumps(effort, ensure_ascii=False)}"))
    content = "\n".join(rows).replace("\x7f", "\\u007f") + "\n"
    parse_config(content)
    return content


def history_time(value, now: datetime | None = None) -> str:
    """Short local time of a saved run, such as «15 дек, 11:36»."""
    if not isinstance(value, str):
        return "время неизвестно"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    now = now or datetime.now()
    label = f"{moment.day} {MONTHS[moment.month - 1]}"
    if moment.year != now.year:
        label += f" {moment.year}"
    return f"{label}, {moment:%H:%M}"


def duration_text(seconds: float) -> str:
    minutes, seconds = divmod(int(max(0, seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def install_qt_translations(app) -> bool:
    """Translate Qt's own buttons and dialogs (Cancel, Yes, No) to match the Russian interface."""
    translator = QTranslator()
    directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if not translator.load(QLocale(QLocale.Language.Russian, QLocale.Country.Russia), "qtbase", "_", directory):
        return False
    _TRANSLATORS.append(translator)  # Qt does not own an installed translator; keep it alive with the app.
    app.installTranslator(translator)
    return True


TITLE = "Литературный перевод"


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setAcceptDrops(True)
        self.preferences = QSettings("AI Translator", "Desktop")
        self.process = None
        self.job_selection = None
        self.job_versions = False
        self.job_book = ""
        self.job_made_with = ""
        self.job_started = None
        self.last_progress = None
        self.checked_provider = None
        self.pace = Pace()
        self.inspect_files = None
        self.pending_glossary = {}
        self.collected_glossary = {}
        # Spellings of the glossaries the runs read: the user's own terms, not ones the runs collected.
        self.user_terms: set[str] = set()
        self.review_read_error = ""
        self.stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.stderr = ""
        self.job_config = None
        self.job_state = None
        self.job_snapshot = None
        self.budget_final_received = False
        self.limit_tighten_only = False
        self.worker_group = None
        self.provider_key = None
        self.cancel_requested = False
        self.close_when_finished = False
        self.last_output = None
        self.last_output_selection = None
        # Chapters that the last run took, all the chapters of its book, and how many to add each time.
        self.taken_chapters: tuple[int, int, int] | None = None
        self.pending_output = None
        self.pending_export = None
        self.pending_sample = []
        self.pending_review = None
        self.fix_lists: TemporaryDirectory | None = None
        self.reading_book = ""
        self.settled_doubts: set[str] = set()
        self.output_paths = {}
        self.glossary_paths = {}
        self.encodings = {}
        self.book_files = {}
        self.log_progress = None
        self.output_selection = None
        self.worker_success = ""
        self.worker_error = ""
        self.worker_failure: dict | None = None
        self.stdout = b""
        self.plan_inputs = None
        self.plan_text = ""
        self.chapter_entries = ()
        self.matching_chapters = 0
        self.job_action = None
        self.job_matches_source = False
        self.job_events = {}
        self.job_fixes: dict[str, list[str]] = {}

        workspace = QWidget()
        outer = QVBoxLayout(workspace)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.setSpacing(12)
        heading = QLabel("Литературный перевод")
        font = heading.font()
        font.setPointSize(font.pointSize() + 10)
        font.setBold(True)
        heading.setFont(font)
        outer.addWidget(heading)
        outer.addWidget(QLabel("Китайский → русский"))

        splitter = QSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(splitter, 1)
        self.options = QTabWidget()
        splitter.addWidget(self.options)
        setup = QWidget()
        self._add_form_tab(setup, "Книга")
        form = self.form = SectionForm(setup)
        form.setContentsMargins(14, 16, 14, 14)
        form.setSpacing(10)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)

        self.source = self._path_field(form, "Исходная книга", FORMATS, choose=self._browse_books)
        self.source.textEdited.connect(self._paste_text)
        self.source.returnPressed.connect(self._open_typed)
        self.source_browse = self.last_browse_button
        self.source_browse.setToolTip("Выбрать книгу · Ctrl+O. Можно выбрать или перетащить сразу несколько книг EPUB и FB2: они переведутся по очереди")
        # The books that wait for this one, with the settings that the window has now.
        self.queue: list[Path] = []
        self.queue_done: list[tuple[str, bool]] = []
        self.queue_limit: int | None = None
        # The finished books of the queue and how many places in each are worth a look.
        self.queue_doubts: dict[str, int] = {}
        self.queue_label = QLabel("")
        self.queue_label.setTextFormat(Qt.TextFormat.PlainText)
        self.queue_label.setWordWrap(True)
        self.queue_label.setAccessibleName("Очередь книг")
        self.queue_clear = QPushButton("Убрать очередь")
        self.queue_clear.clicked.connect(self._clear_queue)
        form.addRow("Затем", self.queue_clear)
        # The names take the whole width: a wrapped label inside a row would be cut.
        form.addRow(self.queue_label)
        self.restore_run = QPushButton("Восстановить")
        self.forget_run = QPushButton("Очистить")
        self.recent_runs = QPushButton("Недавние…")
        self.recent_runs.clicked.connect(self._show_history)
        self.restore_run.setAccessibleName("Восстановить параметры последнего запуска")
        self.forget_run.setAccessibleName("Забыть параметры последнего запуска")
        self.restore_run.clicked.connect(self._restore_last_run)
        self.forget_run.clicked.connect(self._forget_last_run)
        last_run_actions = QHBoxLayout()
        last_run_actions.addWidget(self.recent_runs)
        last_run_actions.addWidget(self.restore_run)
        last_run_actions.addWidget(self.forget_run)
        form.addRow("Запуски", last_run_actions)
        self.operation = QComboBox()
        self.operation.setAccessibleName("Действие")
        for key, label in OPERATIONS.items():
            self.operation.addItem(label, key)
        form.addRow("Действие", self.operation)
        self.first = self._spin(form, "С главы", 1, 100000, 1)
        self.first.setToolTip("Если начало книги вы уже читали, начните с главы, на которой остановились. "
                              "Предисловие в оглавлении считается главой.")
        self.until = self._spin(form, "По главу", 0, 100000, 0)
        self.until.setSpecialValueText("Последнюю")
        self.until.setToolTip("Последняя глава, которую взять. Остальное можно перевести потом: увеличьте число и запустите ещё раз, "
                              "готовые главы возьмутся из кеша. Предисловие в оглавлении считается главой.")
        self.ready = self._path_field(form, "Готовый перевод", BOOKS)
        self.ready.setPlaceholderText("Если начало уже перевели")
        self.ready.setToolTip("Чужой или прежний перевод этой книги, хотя бы и неполный. Его абзацы войдут в книгу как есть, имена станут "
                              "глоссарием, а модель переведёт только остальное.")
        self.ready_row = self.last_browse_row
        self.chapter = QComboBox()
        self.chapter_revision = None
        self.chapter_model = ChapterListModel(self.chapter)
        self.chapter_model.set_rows([("По пакетам", None, None)])
        self.chapter.setModel(self.chapter_model)
        self.chapter.setAccessibleName("Глава для пробы")
        self.chapter.setToolTip("Номер записи оглавления учитывает предисловие. Название берётся из книги.")
        self.chapter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.chapter.setMinimumContentsLength(12)
        self.load_chapters = QPushButton("Загрузить оглавление")
        self.load_chapters.clicked.connect(lambda: self.start("chapters"))
        chapter_row = self.chapter_row = QHBoxLayout()
        chapter_row.addWidget(self.chapter, 1)
        chapter_row.addWidget(self.load_chapters)
        form.addRow("Глава для пробы", chapter_row)
        self.chapter_search = QLineEdit(placeholderText="Название или номер записи")
        self.chapter_search.setAccessibleName("Поиск в оглавлении")
        self.chapter_search.textChanged.connect(lambda: self._filter_chapters())
        self.chapter_search.returnPressed.connect(self._select_search_match)
        self.chapter_count = QLabel()
        self.chapter_count.setWordWrap(True)
        form.addRow("Поиск", self.chapter_search)
        form.addRow(self.chapter_count)
        self.chapter_multiple = QPushButton("Выбрать несколько…")
        self.chapter_multiple.clicked.connect(self._pick_chapters)
        self.chapter_boundaries = QPushButton("Показать границы")
        self.chapter_boundaries.setToolTip("Показать первый и последний абзац выбранной пробы. Запросов к модели не будет.")
        self.chapter_boundaries.clicked.connect(lambda: self.start("boundaries"))
        chapter_actions = self.chapter_actions = QHBoxLayout()
        chapter_actions.addWidget(self.chapter_multiple)
        chapter_actions.addWidget(self.chapter_boundaries)
        form.addRow(chapter_actions)
        self.batches = self._spin(form, "Пакетов в пробе", 1, 1000, 1)
        self.start_batch = self._spin(form, "Первый пакет пробы", 1, 100000, 1)
        self.batches.setToolTip("Книга идёт к модели пакетами: это несколько абзацев подряд, один запрос.")
        self.start_batch.setToolTip("Пакеты считаются от начала книги: 1 — самое начало.")
        self.spread = QCheckBox("Из разных мест книги")
        self.spread.setToolTip("Начало, середина и конец вместо пакетов подряд: видно, как модель справится с диалогами, "
                               "боями и описаниями, а не только с первой главой")
        self.spread.clicked.connect(lambda on: self.batches.setValue(3) if on and self.batches.value() == 1 else None)
        form.addRow(self.spread)
        self.fix_phrase = QLineEdit()
        self.fix_phrase.setAccessibleName("Фраза из абзаца")
        self.fix_phrase.setPlaceholderText("Скопируйте из готовой книги или оригинала")
        form.addRow("Фраза из абзаца", self.fix_phrase)
        self.fix_remark = QLineEdit()
        self.fix_remark.setAccessibleName("Замечание")
        self.fix_remark.setPlaceholderText("Что исправить, необязательно")
        form.addRow("Замечание", self.fix_remark)
        self.fix_text = QPlainTextEdit()
        self.fix_text.setAccessibleName("Свой текст")
        self.fix_text.setPlaceholderText("Готовый текст абзаца, если модель не нужна")
        self.fix_text.setTabChangesFocus(True)
        self.fix_text.setFixedHeight(72)
        form.addRow("Свой текст", self.fix_text)
        self.old_name, self.new_name = QLineEdit(), QLineEdit()
        # What the window has put there from the reports.
        self.offered_renames: dict[str, str] = {}
        for field, label, hint in ((self.old_name, "Имя в книге", "Чен Вей"), (self.new_name, "Новое написание", "Чэнь Вэй; пусто — вернуть прежнее")):
            field.setAccessibleName(label)
            field.setPlaceholderText(hint)
            field.setToolTip("Имя меняется во всей готовой книге, во всех падежах и без запросов к модели. Следующие запуски этой книги "
                             "тоже пишут новое. Несколько имён разделяйте точкой с запятой.")
            form.addRow(label, field)
        self.renamed = QLabel("")
        self.renamed.setTextFormat(Qt.TextFormat.PlainText)
        self.renamed.setWordWrap(True)
        self.renamed.setAccessibleName("Уже заменённые имена")
        form.addRow(self.renamed)
        self.fix_undo = QCheckBox("Вернуть абзацу прежний перевод")
        self.fix_undo.toggled.connect(self._update_fix)
        self.fix_text.textChanged.connect(self._update_fix)
        form.addRow(self.fix_undo)
        self.fix_file = self._path_field(form, "Или список исправлений", "Список или таблица (*.txt *.csv *.xlsx *.tmx)")
        self.fix_file.setPlaceholderText("Файл с замечаниями или исправленная таблица")
        self.fix_file.textChanged.connect(self._update_fix)
        self.fix_file_row = self.last_browse_row
        self.save_fixes = QPushButton("Сохранить сделанные исправления…")
        self.save_fixes.setToolTip("Список исправленных абзацев этой книги, например для другого компьютера.")
        self.save_fixes.clicked.connect(self._save_fixes)
        form.addRow(self.save_fixes)
        self.book_format = QComboBox()
        self.book_format.setAccessibleName("Формат перевода")
        # The format of the book that the choice belongs to.
        self.format_of = ".txt"
        self.book_format.setToolTip("Перевод можно сохранить в другом формате: собрать книгу EPUB или FB2 с главами и оглавлением, документ Word, страницу для браузера, PDF для печати или архив, где каждая глава — свой файл TXT.")
        for extension in output_suffixes(Path("book.txt")):
            self.book_format.addItem({".zip": "Главы отдельными файлами, ZIP", ".docx": "Документ Word, DOCX", ".html": "Страница для браузера, HTML", ".pdf": "PDF для печати"}.get(extension, extension[1:].upper()), extension)
        form.addRow("Формат", self.book_format)
        self.output = self._path_field(form, "Сохранить в", "", save=True)
        self.cover = self._path_field(form, "Обложка", "Картинки (*.jpg *.jpeg *.png)")
        self.cover.setPlaceholderText("JPEG или PNG, необязательно")
        self.cover_row = self.last_browse_row
        self.title = QLineEdit()
        self.title.setPlaceholderText("Из первых строк книги")
        self.title.setToolTip("Название на титульном листе и в библиотеке читалки. Нужно, если его нет в начале файла или оно переведено иначе.")
        form.addRow("Название", self.title)
        self.author = QLineEdit()
        self.author.setPlaceholderText("Из первых строк книги")
        form.addRow("Автор", self.author)
        self.provider = QComboBox()
        self.provider.setAccessibleName("Провайдер")
        for key, label in PROVIDERS.items():
            self.provider.addItem(label, key)
        form.addRow("Провайдер", self.provider)
        self.provider_hint = QLabel()
        self.provider_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.provider_hint.setWordWrap(True)
        form.addRow(self.provider_hint)
        self.terms_heading = form.add_section("Имена и термины")
        self.glossary = self._path_field(form, "Готовый глоссарий", "Глоссарий (*.json *.csv *.tsv *.txt *.xlsx)")
        self.edit_glossary = QPushButton("Редактировать глоссарий…")
        self.edit_glossary.clicked.connect(lambda: self._edit_glossary())
        form.addRow(self.edit_glossary)
        self.save_glossary = self._path_field(form, "Сохранить глоссарий", ";;".join(GLOSSARY_FILTERS), save=True)
        self.series = self._path_field(form, "Имена серии", "JSON (*.json)", save=True)
        self.series.setPlaceholderText("Один файл на все тома")
        self.series.setToolTip("Общий файл имён для томов одной серии: каждый переведённый том дополняет его, а следующий "
                               "берёт имена из него. Для первого тома назовите новый файл.")
        self.auto_glossary = QCheckBox("Собирать термины автоматически")
        self.auto_glossary.setChecked(True)
        form.addRow(self.auto_glossary)
        self.character_notes = QCheckBox("Отмечать пол и речь героев")
        self.character_notes.setToolTip("Сбор терминов запишет, кто герой: пол, возраст, манера речи. Перевод учтёт это при "
                                        "выборе рода и тона. Термины будут запрошены заново.")
        form.addRow(self.character_notes)
        self.quality_heading = form.add_section("Качество")
        self.edit = QCheckBox("Включить литературную редактуру")
        form.addRow(self.edit)
        self.edit_ready = QCheckBox("Редактировать и готовый перевод")
        self.edit_ready.setToolTip("Без этой отметки абзацы из поля «Готовый перевод» остаются как есть.")
        form.addRow(self.edit_ready)
        self.review_edits = QCheckBox("Сверять редактуру с оригиналом")
        self.edit.toggled.connect(self._update_form)
        self.auto_glossary.toggled.connect(self._update_form)
        self.review_edits.toggled.connect(self._update_form)
        form.addRow(self.review_edits)
        self.repair_review = QCheckBox("Исправлять общие ошибки при сверке")
        self.repair_review.setToolTip("Проверяет каждый пакет и может предложить исправленный текст. "
                                      "Без кеша обычно нужен запрос на пакет. При ошибке возможен повтор.")
        self.repair_review.toggled.connect(self._update_form)
        form.addRow(self.repair_review)
        # Not saved between sessions: a retry spends requests, so it is asked for one run at a time.
        self.retry_kept_drafts = QCheckBox("Повторить неудачную редактуру")
        self.retry_kept_drafts.setToolTip("Если редактура или сверка пакета не удалась, перевод хранит "
                                          "черновик и больше не запрашивает её. Отметьте, чтобы запросить заново.")
        form.addRow(self.retry_kept_drafts)
        self.proofreading = QCheckBox("Найти места, которые стоит проверить")
        self.proofreading.setToolTip("После перевода вкладка «Вычитка» назовёт ошибки в именах, род героев, потерянные фразы и числа.\n"
                                     "Проверка не обращается к модели.")
        self.proofreading.setChecked(True)
        form.addRow(self.proofreading)
        self.mend = QCheckBox("Сразу исправлять явные ошибки")
        self.mend.setToolTip("Имя не по глоссарию, сменившийся род героя и слово латиницей модель переведёт заново, "
                             "по одному запросу на абзац.\nОстальные места останутся во вкладке «Вычитка».")
        form.addRow(self.mend)
        self.mend_doubts = QCheckBox("И места, где изменился смысл или число")
        self.mend_doubts.setToolTip("Модель переведёт заново и сомнительные места: потерянное «не», слово наоборот, другое число или единицу.\n"
                                    "По одному запросу на абзац. Новый текст принимается, если сомнение исчезло.")
        form.addRow(self.mend_doubts)
        self.book_heading = form.add_section("Готовая книга")
        self.bilingual = QCheckBox("Китайский оригинал под каждым абзацем")
        self.bilingual.setToolTip("Двуязычная книга собирается из готового перевода без новых запросов.")
        form.addRow(self.bilingual)
        self.name_list = QCheckBox("Глава «Имена и термины» в конце книги")
        self.name_list.setToolTip("Имена с иероглифами и пояснениями из глоссария, а также китайские меры, титулы и предметы, которые перевод\n"
                                  "оставил русскими буквами: «шичэнь», «лян», «сюцай». Новых запросов нет.")
        form.addRow(self.name_list)
        self.footnotes = QCheckBox("Сноски к китайским словам")
        self.footnotes.setToolTip("Меры, титулы и предметы, которые перевод оставил русскими буквами, поясняются сноской у первого упоминания:\n"
                                  "«шичэнь», «ли», «сюцай». Новых запросов нет.")
        form.addRow(self.footnotes)
        self.skip_site_lines = QCheckBox("Убрать вставки сайта")
        self.skip_site_lines.setToolTip("Строки вроде «本章完», адреса сайтов и просьбы о голосах не переводятся и не попадают "
                                        "в книгу. Отмечайте до начала перевода.")
        form.addRow(self.skip_site_lines)
        self.text_heading = form.add_section("Исходный TXT")
        self.encoding = QLineEdit()
        self.encoding.setAccessibleName("Кодировка TXT")
        self.encoding.setPlaceholderText("Автоопределение")
        form.addRow("Кодировка TXT", self.encoding)
        self.txt_map = self._path_field(form, "Карта TXT", "JSON (*.json)")
        self.txt_map.setPlaceholderText("Автоматическое оглавление")
        self.txt_map_row = self.last_browse_row
        self.txt_map_editor = QPushButton("Редактировать карту TXT…")
        self.txt_map_editor.clicked.connect(self._edit_txt_map)
        form.addRow(self.txt_map_editor)
        self.run_heading = form.add_section("Ход работы")
        self.leave_failed = QCheckBox("Не останавливаться на неудачном абзаце")
        self.leave_failed.setToolTip("Без отметки перевод остановится на таком абзаце. С отметкой книга будет готова "
                                     "целиком, а оставшиеся абзацы названы во вкладке «Итог».")
        form.addRow(self.leave_failed)
        self.budget = self._spin(form, "Лимит запросов на запуск", -1, 100000, 20)
        self.budget.setSpecialValueText("Без лимита")
        self.budget.setToolTip("0 позволяет использовать только кеш. Лимит учитывает исправления.")
        self.max_cost = self._spin(form, "Предел цены запуска, $", 0, 10000, 0)
        self.max_cost.setSpecialValueText("Без предела")
        self.max_cost.setToolTip("Запуск остановится, когда его запросы обойдутся примерно в столько долларов. Готовое останется в кеше. "
                                 "Сколько стоит вся книга, скажет проба.")
        self.wait_for_limit = QCheckBox("Ждать сброса лимита подписки и продолжать")
        self.wait_for_limit.setToolTip("Codex, Claude Code и Antigravity сообщают, когда сбросится лимит. Сбой сети такой запуск тоже "
                                       "пережидает дольше, до двух часов. Отметьте, чтобы "
                                       "перевод дождался этого времени сам, например ночью. Не закрывайте окно.")
        form.addRow(self.wait_for_limit)
        self.cache = self._path_field(form, "Файл кеша", "База SQLite (*.sqlite3 *.sqlite *.db);;Все файлы (*)",
                                      save=True, suffix=".sqlite3")
        self.cache.setPlaceholderText("Рядом с исходником")
        self.cache.setToolTip("Выберите существующий кеш или введите путь к новому файлу.")
        self.total_budget_mode = QComboBox()
        self.total_budget_mode.setAccessibleName("Режим общего лимита запросов")
        self.total_budget_mode.addItems(["Из кеша", "Установить", "Снять"])
        self.total_budget = QSpinBox()
        self.total_budget.setRange(0, 1000000)
        self.total_budget.setValue(100)
        self.total_budget.setAccessibleName("Общий лимит запросов")
        self.total_budget.setEnabled(False)
        self.total_budget_mode.currentIndexChanged.connect(lambda index: self.total_budget.setEnabled(index == 1))
        self.total_budget_mode.currentIndexChanged.connect(lambda _: self._use_stricter_limit(False))
        self.total_budget.valueChanged.connect(lambda _: self._use_stricter_limit(False))
        self.source.textChanged.connect(lambda: self.total_budget_mode.setCurrentIndex(0))
        self.cache.textChanged.connect(lambda: self.total_budget_mode.setCurrentIndex(0))
        budget_row = QHBoxLayout()
        budget_row.addWidget(self.total_budget_mode)
        budget_row.addWidget(self.total_budget)
        form.addRow("Общий лимит запросов", budget_row)

        model_page = QWidget()
        self._add_form_tab(model_page, "Модели и стиль")
        model_form = QFormLayout(model_page)
        model_form.setContentsMargins(14, 16, 14, 14)
        model_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        stage_grid = QGridLayout()
        stage_grid.setColumnStretch(0, 3)
        stage_grid.setColumnStretch(1, 2)
        stage_grid.addWidget(QLabel("Модель"), 0, 0)
        stage_grid.addWidget(QLabel("Уровень рассуждения"), 0, 1)
        self.models = []
        for row, stage in enumerate(STAGE_LABELS):
            model, effort = QComboBox(), QComboBox()
            for editor in (model, effort):
                editor.setEditable(True)
                editor.lineEdit().setMaxLength(2**31 - 1)
                editor.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                editor.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            model.setMinimumContentsLength(13)
            effort.setMinimumContentsLength(7)
            model.setAccessibleName(f"{stage} — модель")
            effort.setAccessibleName(f"{stage} — уровень рассуждения")
            model.setToolTip("Выберите модель или введите идентификатор, доступный вашему аккаунту.")
            effort.setToolTip("Доступные уровни зависят от модели. «Авто» оставляет выбор провайдеру.")
            stage_grid.addWidget(QLabel(stage), row * 2 + 1, 0, 1, 2)
            stage_grid.addWidget(model, row * 2 + 2, 0)
            stage_grid.addWidget(effort, row * 2 + 2, 1)
            self.models.append((model, effort))
        model_form.addRow(stage_grid)
        self.reset_models = QPushButton("Модели и уровни рассуждения по умолчанию")
        self.reset_models.clicked.connect(self._reset_models)
        model_form.addRow(self.reset_models)
        self.fandom = QLineEdit()
        self.fandom.setAccessibleName("Фэндом")
        self.fandom.setMaxLength(2**31 - 1)
        self.style_edit = QPlainTextEdit()
        self.style_edit.setAccessibleName("Стиль")
        self.imported_style = None
        self.style_edit.textChanged.connect(lambda: setattr(self, "imported_style", None))
        self.style_edit.setPlaceholderText("Например, живой диалог и сдержанный тон")
        self.style_edit.setMaximumHeight(105)
        model_form.addRow("Фэндом", self.fandom)
        model_form.addRow("Стиль", self.style_edit)
        self.style_examples = QPushButton("Добавить готовое пожелание…")
        menu = QMenu(self.style_examples)
        menu.setToolTipsVisible(True)
        for name, wish in STYLES.items():
            action = menu.addAction(name)
            action.setToolTip(wish)
            action.triggered.connect(lambda _=False, wish=wish: self._add_style(wish))
        self.style_examples.setMenu(menu)
        model_form.addRow(self.style_examples)
        self.batch_size = self._spin(model_form, "Символов в пакете", 400, 12000, 2400)
        self.batch_size.valueChanged.connect(self._show_sample_size)
        self.batches.valueChanged.connect(self._show_sample_size)
        self._show_sample_size()
        self.parallel = self._spin(model_form, "Глав одновременно", 1, MAX_PARALLEL, 1)
        # The text sent around each batch is part of every request, so a change means new answers, not cached ones.
        self.context_before = self._spin(model_form, "Контекст до пакета, символов", 0, MAX_CONTEXT_CHARS, 700)
        self.context_after = self._spin(model_form, "Контекст после пакета, символов", 0, MAX_CONTEXT_CHARS, 400)
        for spin in (self.context_before, self.context_after):
            spin.setToolTip("Соседний текст, который модель видит рядом с пакетом. "
                            "После изменения пакеты переводятся заново, а не берутся из кеша.")
        self.parallel.setToolTip(
            "Больше 1 — главы переводятся параллельно. Каждая глава начинается с китайского контекста "
            "вместо русского перевода предыдущей, поэтому прежний кеш используется только для первой главы."
        )
        # A spin box only accepts positive whole seconds, so an invalid timeout can no longer be typed or saved.
        self.timeout = QDoubleSpinBox()
        self.timeout.setDecimals(0)
        self.timeout.setRange(1, MAX_TIMEOUT)
        self.timeout.setValue(DEFAULT_TIMEOUT)
        self.timeout.setSuffix(" с")
        self.timeout.setGroupSeparatorShown(False)
        self.timeout.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self.timeout.setAccessibleName("Тайм-аут запроса, с")
        model_form.addRow("Тайм-аут запроса", self.timeout)
        profile_actions = QHBoxLayout()
        self.load_profile = QPushButton("Загрузить TOML…")
        self.save_profile = QPushButton("Сохранить TOML…")
        self.load_profile.clicked.connect(self._choose_profile)
        self.save_profile.clicked.connect(self._export_profile)
        profile_actions.addWidget(self.load_profile)
        profile_actions.addWidget(self.save_profile)
        model_form.addRow(profile_actions)

        self.results = QTabWidget()
        self.wide = QToolButton()
        self.wide.setText("Скрыть настройки")
        self.wide.setAutoRaise(True)
        self.wide.setToolTip("Отдать книге всё окно и вернуть настройки · F9")
        self.wide.clicked.connect(self._toggle_options)
        self.results.setCornerWidget(self.wide)
        splitter.addWidget(self.results)
        splitter.setSizes([490, 570])
        # A narrower panel would hide the ends of its rows, the buttons «Обзор…» among them.
        self.options.setMinimumWidth(setup.minimumSizeHint().width() + self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent) + 8)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setAccessibleName("Журнал перевода")
        self.log.setMaximumBlockCount(1000)
        self.log.setPlaceholderText(FIRST_STEPS)
        self.preview = SamplePreview()
        self.preview.setAccessibleName("Двуязычная проба")
        self.results.addTab(self.log, "Журнал")
        self.results.addTab(self.preview, "Проба")
        self.preview.open_term.connect(self._open_sample_term)
        self.plan_summary = QPlainTextEdit(PLAN_EMPTY, readOnly=True)
        self.plan_summary.setAccessibleName("План запуска")
        self.results.addTab(self.plan_summary, "План")
        self.run_summary = QPlainTextEdit(readOnly=True)
        self.run_summary.setAccessibleName("Итог запуска")
        self.results.addTab(self.run_summary, "Итог")
        self.review_summary = ProofreadingView()
        self.review_summary.save.clicked.connect(self._save_review)
        self.review_summary.fix.clicked.connect(self._fix_reviewed)
        self.review_summary.fix_all.clicked.connect(self._fix_doubts)
        self.review_summary.read.clicked.connect(self._read_reviewed)
        self.results.addTab(self.review_summary, "Вычитка")
        self.reading = ReadingView()
        self.reading.fix.clicked.connect(lambda: self._prepare_fix(self.reading.original(), self.reading.remark()))
        self.reading.apply_edits.connect(self._apply_edits)
        self.reading.save.clicked.connect(self._save_table)
        self.reading.choose_table.connect(self._compare_table)
        self.reading.take_back.connect(self._take_back)
        self.reading.is_right.connect(self._right_in_reading)
        # Edits of the books that were closed before the edits reached them.
        self.left_edits: dict[str, list[tuple[str, str]]] = self._stored_edits()
        self.left_places = self._stored_places()
        with suppress(TypeError, ValueError):
            self.reading.set_zoom(int(self.preferences.value("readingZoom", 0)))
        self.reading.zoomed.connect(lambda points: self.preferences.setValue("readingZoom", points))
        self.reading.load.clicked.connect(lambda: self.start("read"))
        self.reading.check.clicked.connect(self._check_translation)
        self.reading.unite.clicked.connect(self._unite_books)
        self.results.addTab(self.reading, "Чтение")

        self.status = QLabel("Выберите книгу: TXT, EPUB, FB2, Word, PDF или Kindle.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self.budget_status = QLabel()
        self.budget_status.setTextFormat(Qt.TextFormat.PlainText)
        self.budget_status.hide()
        self.source.textChanged.connect(self.budget_status.hide)
        for field in (self.old_name, self.new_name):
            self.source.textChanged.connect(field.clear)
        self.cache.textChanged.connect(self.budget_status.hide)
        outer.addWidget(self.budget_status)
        self.progress = QProgressBar()
        self.progress.setAccessibleName("Ход выполнения")
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        outer.addWidget(self.progress)
        buttons = QHBoxLayout()
        self.inspect = QPushButton("Оценить запросы")
        self.inspect.setToolTip("Ctrl+I")
        self.run = QPushButton("Перевести")
        self.run.setToolTip("Ctrl+Enter")
        self.run.setDefault(True)
        self.stop = QPushButton("Остановить")
        self.stop.setToolTip("Esc")
        self.stop.setDisabled(True)
        self.open_result = QPushButton("Открыть результат")
        self.open_result.setDisabled(True)
        self.check_login = QPushButton("Проверить вход")
        buttons.addWidget(self.check_login)
        buttons.addWidget(self.inspect)
        buttons.addWidget(self.run)
        buttons.addWidget(self.stop)
        buttons.addStretch()
        self.following = QPushButton()
        self.following.setToolTip("Готовые главы возьмутся из кеша, запросы уйдут только на новые.")
        self.following.hide()
        buttons.addWidget(self.following)
        buttons.addWidget(self.open_result)
        outer.addLayout(buttons)

        self.setCentralWidget(workspace)
        self.book_format.setCurrentIndex(max(0, self.book_format.findData(self.preferences.value("bookFormat", ".txt"))))
        self.edit.setChecked(self.preferences.value("edit", False, type=bool))
        self.review_edits.setChecked(self.preferences.value("reviewEdits", False, type=bool))
        self.repair_review.setChecked(self.preferences.value("repairReview", False, type=bool))
        self.auto_glossary.setChecked(self.preferences.value("autoGlossary", True, type=bool))
        self.character_notes.setChecked(self.preferences.value("characterNotes", False, type=bool))
        self.skip_site_lines.setChecked(self.preferences.value("skipSiteLines", False, type=bool))
        self.wait_for_limit.setChecked(self.preferences.value("waitForLimit", False, type=bool))
        self.fandom.setText(self._stored_text("fandom"))
        self._set_style(self._stored_text("style"))
        # A hand-edited or damaged value falls back to the default rather than to 0, which would forbid requests.
        self.budget.setValue(self._stored_int("budget", 20, self.budget.minimum(), self.budget.maximum()))
        self.max_cost.setValue(self._stored_int("maxCost", 0, 0, self.max_cost.maximum()))
        self.batch_size.setValue(self._stored_int("batchSize", 2400, self.batch_size.minimum(),
                                                  self.batch_size.maximum()))
        self.parallel.setValue(self._stored_int("parallel", 1, self.parallel.minimum(), self.parallel.maximum()))
        self.timeout.setValue(self._stored_int("timeout", DEFAULT_TIMEOUT, 1, MAX_TIMEOUT))
        self.context_chars = self._stored_context()
        self.prices = self._stored_prices()
        self.provider.setCurrentIndex(max(0, self.provider.findData(self.preferences.value("provider", "codex"))))
        self._provider_changed()
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self.output.textChanged.connect(self._show_output_format)
        self.book_format.activated.connect(self._format_chosen)
        self.bilingual.toggled.connect(self._update_form)
        self.proofreading.toggled.connect(self._update_form)
        self.mend.toggled.connect(self._update_form)
        self.source.textChanged.connect(self._update_form)
        self.operation.currentIndexChanged.connect(self._update_form)
        self.chapter.currentIndexChanged.connect(self._update_form)
        self.start_batch.valueChanged.connect(self._update_form)
        self.until.valueChanged.connect(self._update_form)
        self.first.valueChanged.connect(self._update_form)
        self.batches.valueChanged.connect(self._update_form)
        self.spread.toggled.connect(self._update_form)
        self.batch_size.valueChanged.connect(self._update_form)
        self.encoding.textChanged.connect(self._update_form)
        self.txt_map.textChanged.connect(self._update_form)
        for signal_ in (
            self.source.textChanged, self.operation.currentIndexChanged, self.chapter.currentIndexChanged,
            self.encoding.textChanged, self.txt_map.textChanged, self.batches.valueChanged, self.start_batch.valueChanged, self.spread.toggled,
            self.until.valueChanged, self.first.valueChanged, self.provider.currentIndexChanged, self.fandom.textChanged, self.style_edit.textChanged,
            self.batch_size.valueChanged, self.parallel.valueChanged, self.timeout.valueChanged, self.cache.textChanged,
            self.context_before.valueChanged, self.context_after.valueChanged,
            self.glossary.textChanged, self.series.textChanged, self.ready.textChanged, self.edit_ready.toggled,
            self.auto_glossary.toggled, self.character_notes.toggled, self.skip_site_lines.toggled, self.edit.toggled, self.review_edits.toggled, self.repair_review.toggled,
            self.retry_kept_drafts.toggled, self.leave_failed.toggled,
            self.budget.valueChanged, self.max_cost.valueChanged, self.total_budget_mode.currentIndexChanged, self.total_budget.valueChanged,
            *(editor.currentTextChanged for models in self.models for editor in models),
        ):
            signal_.connect(self._invalidate_plan)
        self.plan_timer = QTimer(self, interval=1000)
        self.plan_timer.timeout.connect(self._check_plan_files)
        # A long request or a pause before a retry sends no progress; the elapsed time still moves on.
        self.elapsed_timer = QTimer(self, interval=1000)
        self.elapsed_timer.timeout.connect(self._refresh_progress_label)
        self.run.clicked.connect(lambda: self.start(self.operation.currentData()))
        self.inspect.clicked.connect(lambda: self.start("inspect"))
        self.stop.clicked.connect(self.cancel)
        self.open_result.clicked.connect(self._open_result)
        self.following.clicked.connect(self._translate_following)
        self.check_login.clicked.connect(lambda: self.start("doctor"))
        self._add_shortcuts()
        self._refuse_file_drops_in_fields()
        self._restore_layout(splitter)
        self._update_last_run()
        self._update_form()
        self._restore_queue()

    def _restore_queue(self) -> None:
        """The books that still waited when the window was closed. Another window that is open does not see them."""
        try:
            stored = json.loads(self.preferences.value("queue", "[]"))
        except (ValueError, TypeError):
            stored = []
        self.preferences.remove("queue")
        if isinstance(stored, list):
            self.queue = [Path(name) for name in stored if isinstance(name, str) and "\x00" not in name and Path(name).is_file()]
        self._show_queue()
        if self.queue:
            self.status.setText(f"С прошлого раза в очереди книг: {len(self.queue)}. «Восстановить» вернёт книгу и настройки "
                                "последнего запуска, а после неё пойдёт очередь.")

    def _stored_context(self) -> tuple[int, int]:
        return (self._stored_int("precedingChars", 700, 0, MAX_CONTEXT_CHARS),
                self._stored_int("followingChars", 400, 0, MAX_CONTEXT_CHARS))

    def _stored_prices(self) -> dict[str, Price]:
        """The prices of the last profile. The window has no fields for them, but keeps them for the runs and the next profile."""
        try:
            return parse_prices(json.loads(self.preferences.value("prices", "{}", type=str)))
        except (ValueError, TypeError, RecursionError):
            return {}

    def _stored_int(self, key: str, default: int, low: int, high: int) -> int:
        raw = self.preferences.value(key, default)
        if isinstance(raw, bool):
            return default
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            return default
        return value if low <= value <= high else default

    def _stored_text(self, key: str) -> str:
        # A hand-edited INI line with a comma reads back as a list, which a text field cannot take.
        raw = self.preferences.value(key, "")
        return raw if isinstance(raw, str) else ""

    def _add_shortcuts(self):
        for keys, handler in (
            ((QKeySequence.StandardKey.Open,), self.source_browse.click),
            (("Ctrl+Return", "Ctrl+Enter"), self._run_shortcut),
            (("Ctrl+I",), self._inspect_shortcut),
            (("Escape",), self._stop_shortcut),
            (("F9",), self._toggle_options),
        ):
            for key in keys:
                shortcut = QShortcut(QKeySequence(key), self)
                shortcut.activated.connect(handler)

    def _run_shortcut(self):
        if self.run.isEnabled():
            self.run.click()

    def _inspect_shortcut(self):
        if self.inspect.isEnabled():
            self.inspect.click()

    def _stop_shortcut(self):
        if self.stop.isEnabled():
            self.stop.click()

    def _refuse_file_drops_in_fields(self):
        # File managers add the URI as text/plain, so a text field under the cursor would insert file:///… instead of
        # opening the book. Route file drops to the window and keep ordinary text drops working.
        for field in self.findChildren(QLineEdit):
            field.installEventFilter(self)
        for editor in self.findChildren(QPlainTextEdit):
            editor.viewport().installEventFilter(self)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop) and event.mimeData().hasUrls():
            if kind == QEvent.Type.Drop:
                self.dropEvent(event)
            else:
                self.dragEnterEvent(event)
            return True
        return super().eventFilter(watched, event)

    def _restore_layout(self, splitter):
        self.splitter = splitter
        # A damaged entry reads back as text, which restoreGeometry and restoreState refuse with TypeError.
        geometry = self.preferences.value("geometry")
        if not isinstance(geometry, (QByteArray, bytes)):
            geometry = None
        screen = self.screen() or QGuiApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        if geometry is None or not self.restoreGeometry(geometry):
            width, height = 1120, 710
            if available is not None:
                width = min(width, available.width() * 9 // 10)
                height = min(height, available.height() * 9 // 10)
            self.resize(width, height)
        elif available is not None and (self.width() > available.width() or self.height() > available.height()):
            self.resize(min(self.width(), available.width()), min(self.height(), available.height()))
        state = self.preferences.value("splitter")
        if isinstance(state, (QByteArray, bytes)):
            splitter.restoreState(state)
        tab = self.preferences.value("optionsTab", 0)
        try:
            tab = int(tab)
        except (TypeError, ValueError):
            tab = 0
        if 0 <= tab < self.options.count():
            self.options.setCurrentIndex(tab)
        try:
            folded = json.loads(str(self.preferences.value("foldedSections", "[]") or "[]"))
        except ValueError:
            folded = []
        if isinstance(folded, list):
            self.form.fold(name for name in folded if isinstance(name, str))

    def _show_options(self, tab: int | None = None) -> None:
        """Bring the settings back beside the book, on this tab."""
        self.options.setVisible(True)
        self.wide.setText("Скрыть настройки")
        if tab is not None:
            self.options.setCurrentIndex(tab)

    def _toggle_options(self) -> None:
        """The whole window for the book, and back."""
        if self.options.isHidden():
            self._show_options()
            return
        self.options.setVisible(False)
        self.wide.setText("Показать настройки")

    def _point(self, field: QWidget, message: str) -> None:
        """Say what is wrong and put the cursor into the field, whichever tab or section hides it."""
        self.status.setText(message)
        self._show_options(0)
        self.form.reveal(field)
        field.setFocus()

    def _store_layout(self):
        self.preferences.setValue("geometry", self.saveGeometry())
        # The sizes are those of both sides: the next window begins with the settings in sight.
        self.options.setVisible(True)
        self.preferences.setValue("splitter", self.splitter.saveState())
        self.preferences.setValue("optionsTab", self.options.currentIndex())
        self.preferences.setValue("foldedSections", json.dumps(self.form.folded_sections(), ensure_ascii=False))

    def _add_form_tab(self, page, label):
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        self.options.addTab(scroll, label)

    def _path_field(self, form, label, filters, *, save=False, suffix=None, choose=None):
        field = QLineEdit()
        field.setClearButtonEnabled(True)
        field.setAccessibleName(label)
        field.textEdited.connect(lambda shown: self._plain_path(field, shown))
        # In a narrow window the row wraps under its label before the path shrinks to a few letters.
        field.setMinimumWidth(170)
        button = QPushButton("Обзор…")
        button.setAccessibleName(f"Обзор: {label}")
        button.setToolTip(f"Выбрать файл · {label}")

        def browse():
            selection = filters
            placeholder = field.placeholderText()
            # A zipped FB2 keeps both extensions, so the dialog offers and appends .fb2.zip, not .zip.
            default_extension = (".fb2.zip" if placeholder.lower().endswith(".fb2.zip")
                                 else Path(placeholder).suffix)
            extension = suffix or (".json" if filters else default_extension)
            offered = {}
            if save and not selection:
                extensions = [extension] if extension else []
                if field is self.output and self._formats_offered():
                    extensions += [other for other in output_suffixes(Path(f"book{self.format_of}")) if other != extension]
                elif field is self.output and extension == ".json":
                    extensions = list(GLOSSARY_FILES)
                offered = {f"{ending[1:].upper()} (*{ending})": ending for ending in extensions}
                selection = ";;".join(offered) or FORMATS
            if save:
                # Replacing an existing file is confirmed by the window itself before the run starts.
                filename, chosen = QFileDialog.getSaveFileName(self, label, self._browse_start(field), selection,
                                                               options=QFileDialog.Option.DontConfirmOverwrite)
                extension = (offered or GLOSSARY_FILTERS).get(chosen, extension)
            else:
                filename, _ = QFileDialog.getOpenFileName(self, label, self._browse_start(field), selection)
            if filename:
                if save and extension and not Path(filename).suffix:
                    filename += extension
                self.preferences.setValue("lastDirectory", str(Path(filename).parent))
                field.setText(filename)

        button.clicked.connect(choose or browse)
        self.last_browse_button = button
        self.last_browse_row = row = QHBoxLayout()
        row.addWidget(field, 1)
        row.addWidget(button)
        form.addRow(label, row)
        return field

    def _browse_start(self, field) -> str:
        """Start a file dialog at the current value, the suggested output, the book's folder or the last folder."""
        if text := field.text().strip():
            # A bare name means a file beside the book, as a run reads it, not one in the app's working folder.
            return text if field is self.source else str(self._beside_book(text))
        placeholder = field.placeholderText()
        if placeholder and Path(placeholder).is_absolute():
            return placeholder
        source = self.source.text().strip()
        if source and field is not self.source:
            folder = Path(source).absolute().parent
            if folder.is_dir():
                return str(folder)
        last = str(self.preferences.value("lastDirectory", "") or "")
        return last if last and Path(last).is_dir() else ""

    @property
    def context_chars(self) -> tuple[int, int]:
        return self.context_before.value(), self.context_after.value()

    @context_chars.setter
    def context_chars(self, values: tuple[int, int]) -> None:
        self.context_before.setValue(values[0])
        self.context_after.setValue(values[1])

    @staticmethod
    def _spin(form, label, minimum, maximum, value):
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setAccessibleName(label)
        form.addRow(label, spin)
        return spin

    def _provider_changed(self):
        if self.provider_key is not None:
            self._store_models()
        self.provider_key = self.provider.currentData()
        self.form.setRowVisible(self.max_cost, self.provider_key in PAID_PROVIDERS)
        if self.checked_provider is not None and self.checked_provider != self.provider_key and self.process is None:
            # The confirmed sign-in was for the provider chosen before.
            self.status.setText(f"Вход для «{PROVIDERS[self.provider_key]}» ещё не проверялся.")
            self.checked_provider = None
        self.provider_hint.setText({
            "codex": "Подписка ChatGPT · для входа выполните codex login.",
            "claude-code": "Подписка Claude · для входа выполните claude auth login.",
            "openai-api": "Отдельная оплата API · требуется переменная OPENAI_API_KEY.",
            "antigravity": "Личный аккаунт Google · войдите через agy. Модели и лимиты зависят от тарифа.",
            "anthropic-api": "Отдельная оплата API · войдите командой ant auth login или задайте ANTHROPIC_API_KEY. "
                             "Нужно дополнение ai-translator[anthropic].",
        }[self.provider_key])
        settings = load_config(None, self.provider_key)
        names = [entry.name for entry in settings.models.values()]
        choices = list(dict.fromkeys([*names, *EXTRA_MODELS[self.provider_key]]))
        for stage, (model, effort) in zip(STAGES, self.models):
            prefix = f"{self.provider_key}/{stage}"
            model.clear()
            model.addItems(choices)
            _set_combo_value(model, self.preferences.value(f"{prefix}/model", settings.models[stage].name, type=str))
            effort.clear()
            effort.addItems([AUTO_EFFORT, *EFFORT_OPTIONS[self.provider_key]])
            value = self.preferences.value(f"{prefix}/effort", settings.models[stage].reasoning, type=str)
            _set_combo_value(effort, value or AUTO_EFFORT)

    def _reset_models(self):
        self._set_models(load_config(None, self.provider_key))

    def _set_models(self, settings: Settings):
        for stage, (model, effort) in zip(STAGES, self.models):
            _set_combo_value(model, settings.models[stage].name)
            _set_combo_value(effort, settings.models[stage].reasoning or AUTO_EFFORT)

    def _model_values(self):
        for model, effort in self.models:
            value = effort.currentText().strip()
            yield model.currentText().strip(), "" if value == AUTO_EFFORT else value

    def _protected_inputs(self) -> list[Path]:
        source_text = self.source.text().strip()
        source = Path(source_text) if source_text else None
        cache = self.cache.text().strip()
        protected = [source] if source is not None else []
        if txt_map := self.txt_map.text().strip():
            protected.append(self._beside_book(txt_map))
        if self.last_output is not None:
            protected.append(self.last_output)
        if cache:
            state = self._beside_book(cache)
        elif source is not None and is_book(source):
            state = default_state_path(source)
        else:
            return protected
        return list(dict.fromkeys([*protected, state, state_for_reading(state)]))

    def _open_sample_term(self):
        pair = self.preview._current_pair()
        terms = self.preview.terms(pair)
        if not terms or self.process is not None:
            return
        if len(terms) == 1:
            term, spelling = terms[0]
        else:
            choices = {f"{spelling} · {term}": (term, spelling) for term, spelling in terms}
            choice, accepted = ask_item(self, "Глоссарий пробы", "Термин в оригинале", list(choices))
            if not accepted:
                return
            term, spelling = choices[choice]
        self._edit_glossary((term, spelling, self.preview.glossary[term], pair))

    def _book_paragraphs(self) -> list[str]:
        """The original of the chosen book by paragraph, or nothing when it cannot be read as it is set up."""
        source = Path(self.source.text().strip())
        if not source.is_file():
            return []
        is_txt = source.suffix.lower() == ".txt"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            book = read_book(source, (self.encoding.text().strip() or None) if is_txt else None)
        except (ValueError, LookupError, EOFError, OSError, zipfile.BadZipFile, zlib.error):
            return []
        finally:
            QApplication.restoreOverrideCursor()
        return [ANCHOR.sub("", unit.visible_text(unit.source)) for section in book.sections for unit in section]

    def _edit_glossary(self, context=None):
        context = context or None
        current = self.glossary.text().strip()
        # A term of the sample is corrected for this book; the button opens whichever list the run reads.
        of_series = not current and context is None and bool(self.series.text().strip())
        if of_series:
            current = self.series.text().strip()
        try:
            protected = self._protected_inputs()
            if current:
                # The glossary being edited may be saved back over itself, even when the last run collected it.
                edited = self._beside_book(current).absolute()
                protected = [path for path in protected if path.absolute() != edited]
            dialog = GlossaryDialog(self._beside_book(current) if current else None, self, protected=protected, context=context,
                                    suggestions=self._collected_terms(),
                                    suggested_path=self._beside_book("glossary.json"), book=self._book_paragraphs, tables=not of_series)
        except (ValueError, OSError, RecursionError) as exc:
            self.status.setText(f"Не удалось открыть глоссарий. {describe(exc)}")
            return
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.saved_path is not None:
                (self.series if of_series else self.glossary).setText(str(dialog.saved_path))
                self._invalidate_plan()
                self.status.setText(f"Имена серии сохранены · {dialog.saved_path.name}. Они действуют в книгах, которые ещё не начаты."
                                    if of_series else f"Глоссарий сохранён · {dialog.saved_path.name}")
        finally:
            dialog.deleteLater()

    def _collected_terms(self) -> dict:
        """Terms found by the automatic glossary in this book's latest runs, offered for review in the editor."""
        terms = dict(self.collected_glossary)
        for term, entry in self.preview.glossary.items():
            terms.setdefault(term, entry)
        return {term: entry for term, entry in terms.items() if term not in self.user_terms}

    def _beside_book(self, typed: str) -> Path:
        """A bare name in a path field means a file beside the book, as a run reads it."""
        path = Path(typed).expanduser()
        source = self.source.text().strip()
        return Path(source).absolute().parent / path if source and not path.is_absolute() else path

    def _collect_glossary(self) -> None:
        paths = [self.pending_export] if self.pending_export is not None else []
        if self.job_action == "glossary" and self.pending_output is not None:
            paths.append(self.pending_output)
        for path in paths:
            try:
                self.collected_glossary.update(load_glossary(path))
            except (OSError, ValueError, RecursionError) as exc:
                self.log.appendPlainText(f"Не удалось прочитать собранный глоссарий. {describe(exc)}")
        if isinstance(self.pending_glossary, dict):
            self.collected_glossary.update(self.pending_glossary)

    def _store_models(self):
        self.preferences.setValue("provider", self.provider_key)
        for stage, (model, effort) in zip(STAGES, self._model_values()):
            prefix = f"{self.provider_key}/{stage}"
            self.preferences.setValue(f"{prefix}/model", model)
            self.preferences.setValue(f"{prefix}/effort", effort)

    def _store_preferences(self):
        self._store_models()
        for key, value in (
            ("edit", self.edit.isChecked()), ("reviewEdits", self.review_edits.isChecked()),
            ("repairReview", self.repair_review.isChecked()),
            ("autoGlossary", self.auto_glossary.isChecked()),
            ("skipSiteLines", self.skip_site_lines.isChecked()),
            ("characterNotes", self.character_notes.isChecked()), ("waitForLimit", self.wait_for_limit.isChecked()),
            ("fandom", self.fandom.text()), ("style", self._style_text()),
            ("budget", self.budget.value()), ("maxCost", self.max_cost.value()), ("batchSize", self.batch_size.value()),
            ("parallel", self.parallel.value()),
            ("timeout", int(self.timeout.value())),
            ("precedingChars", self.context_chars[0]), ("followingChars", self.context_chars[1]),
            ("prices", json.dumps({model: vars(price) for model, price in self.prices.items()})),
        ):
            self.preferences.setValue(key, value)

    def _run_controls(self):
        return {
            "glossary": self.glossary, "save_glossary": self.save_glossary, "series": self.series, "encoding": self.encoding,
            "auto_glossary": self.auto_glossary, "edit": self.edit, "review_edits": self.review_edits,
            "repair_review": self.repair_review, "proofreading": self.proofreading, "txt_map": self.txt_map,
            "batches": self.batches, "start_batch": self.start_batch, "budget": self.budget, "state": self.cache,
            "wait_for_limit": self.wait_for_limit, "leave_failed": self.leave_failed, "bilingual": self.bilingual, "name_list": self.name_list, "footnotes": self.footnotes, "mend": self.mend, "mend_doubts": self.mend_doubts,
            "cover": self.cover, "title": self.title, "author": self.author, "spread": self.spread, "until": self.until, "first": self.first, "max_cost": self.max_cost,
            "ready": self.ready, "edit_ready": self.edit_ready,
        }

    def _history(self):
        try:
            records = json.loads(self.preferences.value("runHistory", "[]"))
        except (ValueError, TypeError):
            records = []
        if not isinstance(records, list):
            records = []
        try:
            latest = json.loads(self.preferences.value("lastRun", "null"))
        except (ValueError, TypeError):
            latest = None
        history = {}
        for record in (latest, *records):
            if isinstance(record, dict) and all(isinstance(record.get(key), str)
                                                for key in ("source", "action", "output")):
                identity = (os.path.normcase(record["source"]), record["action"], os.path.normcase(record["output"]))
                history.setdefault(identity, record)
        return list(islice(history.values(), HISTORY_LIMIT))

    def _save_history(self, records):
        self.preferences.setValue("runHistory", json.dumps(records, ensure_ascii=False))

    def _show_history(self):
        if self.process is not None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Недавние запуски")
        dialog.resize(760, 490)
        entries = QListWidget()
        entries.setAccessibleName("Книги, время запусков и выходные файлы")
        history = self._history()
        for record in history:
            when = history_time(record.get("time"))
            action = OPERATIONS.get(record["action"], record["action"])
            item = QListWidgetItem(f"{action} · {Path(record['source']).name} · {when}\n"
                                   f"{record['source']} → {record['output']}", entries)
            item.setToolTip(f"{record['source']}\n{record['output']}")
        entries.setCurrentRow(0)
        restore = QPushButton("Продолжить")
        restore.setDefault(True)
        restore.setEnabled(bool(history))
        restore.clicked.connect(dialog.accept)
        entries.itemActivated.connect(lambda _: dialog.accept())
        remove = QPushButton("Удалить из списка")
        remove.setToolTip("Убирает запись из недавних. Книга, перевод и кеш остаются на диске.")
        remove.setEnabled(bool(history))

        def remove_selected():
            row = entries.currentRow()
            if 0 <= row < len(history):
                self._delete_history_record(history.pop(row))
                entries.takeItem(row)
            remove.setEnabled(bool(history))
            restore.setEnabled(bool(history))

        remove.clicked.connect(remove_selected)
        actions = QHBoxLayout()
        actions.addWidget(remove)
        actions.addStretch()
        actions.addWidget(restore)
        layout = QVBoxLayout(dialog)
        layout.addWidget(entries)
        layout.addLayout(actions)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and entries.currentRow() >= 0:
                self._restore_last_run(json.dumps(history[entries.currentRow()], ensure_ascii=False))
        finally:
            dialog.deleteLater()

    def _delete_history_record(self, record: dict) -> None:
        self._save_history([saved for saved in self._history() if saved != record])
        try:
            latest = json.loads(self.preferences.value("lastRun", "null"))
        except (ValueError, TypeError):
            latest = None
        if latest == record:
            self.preferences.remove("lastRun")
        self.preferences.sync()
        self._update_last_run()

    def _update_last_run(self):
        history = self._history()
        available = bool(self.preferences.value("lastRun"))
        self.recent_runs.setEnabled(bool(history))
        if history and not self.preferences.contains("runHistory"):
            self._save_history(history)
            self.preferences.sync()
        self.restore_run.setEnabled(available)
        self.forget_run.setEnabled(available)

    def _remember_last_run(self, action: str, source: Path, output: Path, profile: str) -> str | None:
        record = {"version": 1, "action": action, "source": str(source.absolute()),
                  "output": str(output.absolute()), "profile": profile,
                  "time": datetime.now().astimezone().isoformat(timespec="milliseconds")}
        if action == "sample" and (chapter := self.chapter.currentData()) is not None:
            record["chapter"] = chapter
            record["chapter_label"] = self.chapter.currentText()
            record["chapter_revision"] = self.chapter_revision
        if self.total_budget_mode.currentIndex() == 1:
            record["pending_total_limit"] = self.total_budget.value()
        for key, control in self._run_controls().items():
            if isinstance(control, QCheckBox):
                record[key] = control.isChecked()
            elif isinstance(control, QSpinBox):
                record[key] = control.value()
            else:
                value = control.text().strip()
                record[key] = str(self._beside_book(value).absolute()) if value and control is not self.encoding else value
        snapshot = json.dumps(record, ensure_ascii=False)
        previous = self._history()
        self._save_history(previous)
        self.preferences.setValue("lastRun", snapshot)
        self._save_history(self._history())
        self.preferences.sync()
        self._update_last_run()
        return snapshot if self.preferences.status() == self.preferences.Status.NoError else None

    def _use_stricter_limit(self, enabled: bool) -> None:
        self.limit_tighten_only = enabled
        self.total_budget_mode.setItemText(1, "Ужесточить" if enabled else "Установить")

    def _clear_saved_limit(self, snapshot: str | None) -> None:
        if snapshot is None:
            return
        record = json.loads(snapshot)
        if "pending_total_limit" not in record:
            return
        self.preferences.sync()
        current = json.loads(snapshot)
        record.pop("limit_unconfirmed", None)
        record.pop("pending_total_limit")
        if self._history() and self._history()[0] == current:
            self.preferences.setValue("lastRun", json.dumps(record, ensure_ascii=False))
        self._save_history([record if saved == current else saved for saved in self._history()])
        self.preferences.sync()
        if self.preferences.status() != self.preferences.Status.NoError:
            self.log.appendPlainText("Не удалось обновить параметры общего лимита для восстановления.")

    def _confirm_forget(self) -> bool:
        question = QMessageBox(self)
        question.setIcon(QMessageBox.Icon.Question)
        question.setWindowTitle("Очистить недавние запуски?")
        question.setText("Сохранённые параметры запусков будут удалены. Книги, переводы и кеш останутся на диске.")
        question.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        question.button(QMessageBox.StandardButton.Yes).setText("Очистить")
        question.button(QMessageBox.StandardButton.Cancel).setText("Отмена")
        question.setDefaultButton(QMessageBox.StandardButton.Cancel)
        try:
            return question.exec() == QMessageBox.StandardButton.Yes.value
        finally:
            question.deleteLater()

    def _forget_last_run(self):
        if not self._confirm_forget():
            return
        self.preferences.remove("lastRun")
        self.preferences.remove("runHistory")
        self.preferences.sync()
        self._update_last_run()
        if self.preferences.status() != self.preferences.Status.NoError:
            self.status.setText("Не удалось удалить сохранённые параметры с диска.")

    def _restore_last_run(self, snapshot=None):
        try:
            if not isinstance(snapshot, str):
                snapshot = self.preferences.value("lastRun", "")
            record = json.loads(snapshot)
            if not isinstance(record, dict) or type(record.get("version")) is not int or record["version"] != 1:
                raise ValueError("Версия сохранённых параметров не поддерживается.")
            action, source, output, profile = (record.get(key) for key in ("action", "source", "output", "profile"))
            if (not all(isinstance(value, str) and value for value in (action, source, output, profile))
                    or action not in OPERATIONS):
                raise ValueError("Укажите действие, книгу, выходной файл и профиль.")
            if not all("\x00" not in path and Path(path).is_absolute() for path in (source, output)):
                raise ValueError("Ожидаются абсолютные пути книги и выходного файла.")
            chapter, chapter_label = record.get("chapter"), record.get("chapter_label", "")
            revision = record.get("chapter_revision")
            if isinstance(chapter, list) and len(chapter) >= 2 and all(type(n) is int and n > 0 for n in chapter):
                chapter = tuple(sorted(set(chapter)))
                if len(chapter) == 1:
                    chapter = chapter[0]
            if chapter is not None and (action != "sample" or not (
                                            isinstance(chapter, tuple) or type(chapter) is int and chapter >= 1)
                                        or not isinstance(chapter_label, str)
                                        or (revision is not None and not isinstance(revision, str))):
                raise ValueError("Некорректная сохранённая глава.")
            pending_limit = record.get("pending_total_limit")
            if "pending_total_limit" in record and (
                type(pending_limit) is not int or not -1 <= pending_limit <= self.total_budget.maximum()
            ):
                raise ValueError("Некорректный сохранённый общий лимит.")
            settings = parse_config(profile)
            changes = []
            defaults = {"state": "", "repair_review": False, "txt_map": "", "proofreading": False,
                        "wait_for_limit": False, "leave_failed": False, "bilingual": False, "name_list": False, "footnotes": False, "mend": False, "mend_doubts": False, "cover": "",
                        "spread": False, "series": "", "until": 0, "first": 1, "max_cost": 0}
            for key, control in self._run_controls().items():
                value = record.get(key, defaults.get(key))
                if isinstance(control, QCheckBox) and type(value) is bool:
                    changes.append((control.setChecked, value))
                elif (isinstance(control, QSpinBox) and type(value) is int
                      and control.minimum() <= value <= control.maximum()):
                    changes.append((control.setValue, value))
                elif (isinstance(control, QLineEdit) and isinstance(value, str) and "\x00" not in value
                      and (control is self.encoding or not value or Path(value).is_absolute())):
                    changes.append((control.setText, value))
                else:
                    raise ValueError(f"Некорректное сохранённое поле {control.accessibleName() or key}.")
            state = Path(record["state"]) if record.get("state") else default_state_path(Path(source))
            if not Path(source).is_file():
                raise ValueError(f"Исходный файл не найден: {source}")
            self._apply_profile(settings)
        except (OSError, TypeError, ValueError) as exc:
            self.status.setText(f"Не удалось восстановить запуск. {describe(exc)}")
            return
        self.source.setText(source)
        self.operation.setCurrentIndex(self.operation.findData(action))
        for set_value, value in changes:
            set_value(value)
        if chapter is not None and revision != self.chapter_revision:
            self._set_chapters((), revision)
        self._filter_chapters(selected=chapter, caption=chapter_label or f"Глава {chapter}")
        self._update_form()
        self._invalidate_plan()
        self.output.setText(output)
        self.total_budget_mode.setCurrentIndex(0)
        budget = self._refresh_budget(state)
        ceiling = budget[1] if budget is not None else None
        if pending_limit is not None:
            if pending_limit < 0 or ceiling == pending_limit:
                self._clear_saved_limit(snapshot)
            else:
                self.total_budget.setValue(pending_limit)
                self.total_budget_mode.setCurrentIndex(1)
                self._use_stricter_limit(ceiling is None or ceiling > pending_limit)
        if chapter is None or self._chapter_is_current(Path(source)):
            self.status.setText(f"Параметры восстановлены · {Path(source).name}")

    def _set_style(self, text: str) -> None:
        self.style_edit.setPlainText(text)
        self.imported_style = text

    def _add_style(self, wish: str) -> None:
        """Put a ready wish after the user's own words, once."""
        text = self._style_text().rstrip()
        if wish not in text:
            self.style_edit.setPlainText(f"{text}\n{wish}" if text else wish)
        self.style_edit.setFocus()

    def _style_text(self) -> str:
        if self.imported_style is not None:
            return self.imported_style
        return self.style_edit.document().toRawText().replace("\u2029", "\n")

    def _profile_text(self) -> str:
        self.timeout.interpretText()
        timeout = int(self.timeout.value())
        return config_text(self.provider_key, {
            "models": list(self._model_values()),
            "fandom": self.fandom.text(), "style": self._style_text(),
            "batch_chars": self.batch_size.value(), "timeout": timeout, "parallel": self.parallel.value(),
            "preceding_chars": self.context_chars[0], "following_chars": self.context_chars[1],
            "character_notes": self.character_notes.isChecked(),
            "skip_site_lines": self.skip_site_lines.isChecked(), "prices": self.prices,
        })

    def _load_profile(self, path: Path) -> None:
        settings = load_config(path, None, current=self.provider.currentData())
        self._apply_profile(settings)
        self._store_preferences()

    def _apply_profile(self, settings: Settings) -> None:
        self.provider.setCurrentIndex(self.provider.findData(settings.provider))
        self._set_models(settings)
        self.fandom.setText(settings.fandom)
        self._set_style(settings.style)
        self.batch_size.setValue(settings.batch_chars)
        self.parallel.setValue(settings.parallel)
        self.timeout.setValue(min(settings.timeout, MAX_TIMEOUT))
        self.context_chars = (settings.preceding_chars, settings.following_chars)
        self.prices = settings.prices
        self.character_notes.setChecked(settings.character_notes)
        self.skip_site_lines.setChecked(settings.skip_site_lines)

    def _choose_profile(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Загрузить настройки", "", "TOML (*.toml)")
        if not filename:
            return
        try:
            self._load_profile(Path(filename))
        except (ValueError, OSError, RecursionError) as exc:
            self.status.setText(f"Не удалось загрузить настройки. {describe(exc)}")
            return
        self.status.setText(f"Профиль загружен · {Path(filename).name}")

    def _export_profile(self):
        filename, _ = QFileDialog.getSaveFileName(
            self, "Сохранить настройки", str(self._beside_book("translation.toml")), "TOML (*.toml)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".toml")
        if path.suffix.lower() != ".toml":
            self.status.setText("Выберите обычный файл с расширением .toml.")
            return
        try:
            validate_job_paths(self._protected_inputs(), None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not dialogs._confirm_replace(self, "Заменить профиль?", str(path)):
                return
            content = self._profile_text()
            write_outputs([(path, lambda target: target.write_text(content, encoding="utf-8"))], force=force)
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось сохранить настройки. {describe(exc)}")
            return
        self.status.setText(f"Профиль сохранён · {path.name}")

    def _save_fixes(self):
        source = Path(self.source.text().strip())
        if self.process is not None or not source.is_file():
            return
        try:
            cache = self.cache.text().strip()
            state = state_for_reading(self._beside_book(cache) if cache else default_state_path(source))
            is_txt = source.suffix.lower() == ".txt"
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                book = read_book(source, (self.encoding.text().strip() or None) if is_txt else None, txt_map=self._map_path(),
                                 skip_site_lines=self.skip_site_lines.isChecked())
                entries, renamed = saved_fixes(state, book), saved_renames(state)
            finally:
                QApplication.restoreOverrideCursor()
            if not entries:
                self.status.setText("В этой книге нет исправленных абзацев.")
                return
            filename, _ = QFileDialog.getSaveFileName(self, "Сохранить исправления", str(source.with_suffix(".fixes.txt")),
                                                      "Текст (*.txt)", options=QFileDialog.Option.DontConfirmOverwrite)
            if not filename:
                return
            path = Path(filename)
            if not path.suffix:
                path = path.with_suffix(".txt")
            validate_job_paths(self._protected_inputs(), None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not dialogs._confirm_replace(self, "Заменить список исправлений?", str(path)):
                return
            write_outputs([(path, lambda target: write_wishes(target, entries, renamed))], force=force)
        except (ValueError, LookupError, EOFError, OSError, sqlite3.Error, zipfile.BadZipFile, zlib.error) as exc:
            self.status.setText(f"Не удалось сохранить исправления. {describe(exc)}")
            return
        self.status.setText(f"Исправлений сохранено: {len(entries)} · {path.name}")

    def _settled_doubts(self) -> set[str]:
        """The keys of the doubts that the user has called right."""
        try:
            keys = json.loads(self.preferences.value("settledDoubts", "[]"))
        except (ValueError, TypeError):
            return set()
        return {key for key in keys if isinstance(key, str)} if isinstance(keys, list) else set()

    def _settle_doubts(self, keys: set[str]) -> None:
        """Take the places that the user finds right out of the report, also for the next runs."""
        self.review_summary.items.settle(keys)
        self._mark_doubts()
        self.review_summary.refresh()
        self.preferences.setValue("settledDoubts", json.dumps([*self._settled_doubts() - keys, *keys][-SETTLED_LIMIT:]))
        self.status.setText(f"Больше не показываются места, где всё верно: {len(keys)}.")

    def _right_in_reading(self) -> None:
        """The paragraph chosen in the tab «Чтение» is right, whatever the proofreading says."""
        rows = self.review_summary.items
        if rows is not None and self.process is None:
            doubts = list(rows.mendable.values())
            self._settle_doubts({doubts[row].key for row in self.reading.report_rows()})

    def _fix_doubts(self):
        """Let the user choose among the doubtful places and translate the chosen ones again in one run."""
        source, rows = self.source.text().strip(), self.review_summary.items
        doubts = rows.mendable_of(self.review_summary.chosen_kind()) if rows is not None else []
        if self.process is not None or not doubts:
            return
        dialog = dialogs.DoubtsDialog(doubts, self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            doubts, keep = dialog.chosen(), dialog.outcome == "keep"
            if dialog.outcome == "right":
                self._settle_doubts(dialog.keys())
                return
        finally:
            dialog.deleteLater()
        if keep:
            filename, _ = QFileDialog.getSaveFileName(
                self, "Сохранить список мест для исправления", str(Path(source).with_suffix(".doubts.txt")), "Текст (*.txt)",
                options=QFileDialog.Option.DontConfirmOverwrite)
            if not filename:
                return
            path = Path(filename)
            if not path.suffix:
                path = path.with_suffix(".txt")
        else:
            path = self._fix_list("doubts.txt")
            path.unlink(missing_ok=True)
        try:
            validate_job_paths([*self._protected_inputs(), *([self.last_output] if self.last_output else [])], None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not dialogs._confirm_replace(self, "Заменить список?", str(path)):
                return
            write_outputs([(path, lambda target: write_doubts(target, doubts))], force=force)
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось сохранить список. {describe(exc)}")
            return
        self._start_fix_list(path, start=not keep)
        if keep:
            self.status.setText(f"Список сохранён · {path.name}. Чтобы перевести эти места заново, нажмите «Исправить абзац».")

    def _save_review(self):
        source = self.source.text().strip()
        suggested = Path(source).with_suffix(".proofreading.txt") if source else Path("proofreading.txt")
        filename, _ = QFileDialog.getSaveFileName(self, "Сохранить сводку вычитки", str(suggested), "Текст (*.txt)",
                                                  options=QFileDialog.Option.DontConfirmOverwrite)
        rows = self.review_summary.items
        if not filename or rows is None:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".txt")

        def write(target: Path) -> None:
            with target.open("w", encoding="utf-8") as file:
                file.write(self.review_summary.summary.text() + "\n\n")
                rows.write(file)
        try:
            protected = [*self._protected_inputs(), *([self.last_output] if self.last_output else [])]
            validate_job_paths(protected, None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not dialogs._confirm_replace(self, "Заменить сводку?", str(path)):
                return
            write_outputs([(path, write)], force=force)
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось сохранить сводку. {describe(exc)}")
            return
        self.status.setText(f"Сводка вычитки сохранена · {path.name}")

    def _save_table(self) -> None:
        """Save what the tab «Чтение» shows, with the edits that are not in the book yet, for a spreadsheet."""
        source, rows = self.source.text().strip(), self.reading.rows()
        if not rows:
            return
        filename, chosen = QFileDialog.getSaveFileName(self, "Сохранить таблицу «оригинал и перевод»", str(Path(source).with_suffix(".table.xlsx")),
                                                  "Excel (*.xlsx);;CSV (*.csv);;Память переводов (*.tmx)", options=QFileDialog.Option.DontConfirmOverwrite)
        if not filename:
            return
        path = Path(filename)
        if path.suffix.lower() not in TABLES:
            path = path.with_name(path.name + next((kind for kind in TABLES if kind in chosen), TABLES[0]))
        try:
            validate_job_paths([*self._protected_inputs(), *([self.last_output] if self.last_output else [])], None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not dialogs._confirm_replace(self, "Заменить таблицу?", str(path)):
                return
            write_outputs([(path, lambda target: write_pairs(target, iter(rows), path.suffix.lower()))], force=force)
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось сохранить таблицу. {describe(exc)}")
            return
        self.status.setText(f"Таблица сохранена · {path.name}. Исправленную таблицу примет поле «Или список исправлений».")

    def _compare_table(self) -> None:
        """Show another translation, a book or a table of pairs, beside the one in the tab «Чтение»."""
        source = self.source.text().strip()
        filename, _ = QFileDialog.getOpenFileName(self, "Другой перевод этой книги", str(Path(source).parent),
                                                  "Книга, архив с главами или таблица (*.txt *.epub *.fb2 *.zip *.docx *.doc *.rtf *.odt *.md *.html *.htm *.mhtml *.pdf *.mobi *.azw3 *.xlsx *.csv *.tmx)")
        if not filename:
            return
        try:
            pairs = other_translation(Path(filename), [original for _, original, _ in self.reading.pairs])
        except (OSError, ValueError, csv.Error) as exc:
            self.status.setText(f"Не удалось открыть другой перевод. {describe(exc)}")
            return
        count = self.reading.compare_with(pairs)
        self.status.setText(f"Другой перевод показан рядом, отличий: {count}." if count else
                            "Этот перевод не отличается, или он сделан для другой книги.")

    def _check_translation(self) -> None:
        """Hold a translation from elsewhere against the chosen book and show the doubtful places."""
        chosen = self.source.text().strip()
        source = Path(chosen) if chosen else None
        if source is not None and not source.is_file():
            self.status.setText("Файл оригинала не найден. Выберите его снова или очистите поле «Книга», чтобы проверить один перевод.")
            return
        # Without the original the translation is looked over by itself.
        filename, _ = QFileDialog.getOpenFileName(self, "Готовый перевод этой книги" if source else "Готовый перевод, у которого нет оригинала",
                                                  str(source.parent) if source else self._browse_start(self.source), BOOKS)
        if not filename:
            return
        glossary = self.glossary.text().strip()
        try:
            dialog = CheckDialog(source, Path(filename), self.encoding.text().strip() or None if source is not None and source.suffix.lower() == ".txt" else None,
                                 self._beside_book(glossary) if glossary and source is not None else None, self)
        except Stopped:
            self.status.setText("Проверка остановлена.")
            return
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось проверить перевод. {describe(exc)}")
            return
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
        self.status.setText(dialog.check.summary())
        if dialog.go_on_from or dialog.mend_places:
            self.operation.setCurrentIndex(self.operation.findData("translate"))
            self.first.setValue(1)
            self.until.setValue(0)
            self.ready.setText(filename)
            if dialog.mend_places:
                for mark in (self.proofreading, self.mend, self.mend_doubts):
                    mark.setChecked(True)
                self.status.setText(f"Мест, которые модель переведёт заново: {dialog.check.mendable}, по одному запросу на абзац. Остальной перевод войдёт в книгу как есть. "
                                    "Проверьте параметры и запустите перевод.")
                return
            self.status.setText(f"Готовые главы войдут в книгу как есть, с главы {dialog.go_on_from} её переведёт модель. Проверьте параметры и запустите перевод.")

    def _unite_books(self) -> None:
        """Make one book of several finished ones, in the order of the numbers in their names."""
        names, _ = QFileDialog.getOpenFileNames(self, "Готовые книги, тома или части", self._browse_start(self.source), BOOKS)
        if not names:
            return
        books = in_order(list(map(Path, names)))
        try:
            def read() -> tuple[dict[str, str], Novel]:
                parts = volumes(books)
                return names_apart(parts), unite(parts)

            spellings, book = awaited(self, "Чтение книг…", read)
            suffix = book_suffix(books[0])
            suffix = suffix if suffix in BOOK_FORMATS else ".epub"
            kinds = {".zip": "Главы отдельными файлами (*.zip)"}
            filters = [kinds.get(kind, f"{kind[1:].upper()} (*{kind})") for kind in (suffix, *(kind for kind in BOOK_FORMATS if kind != suffix))]
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", book.title).strip(" .")[:PASTED_NAME] or "Книга"
            filename, chosen = QFileDialog.getSaveFileName(self, f"Соединить книг: {len(books)}" if len(books) > 1 else "Сохранить книгу в другом формате", str(books[0].with_name(name + suffix)), ";;".join(filters),
                                                           options=QFileDialog.Option.DontConfirmOverwrite)
            if not filename:
                self.status.setText("Книги не соединены." if len(books) > 1 else "Книга не сохранена.")
                return
            target = Path(filename)
            if book_suffix(target) not in BOOK_FORMATS:
                target = target.with_name(target.name + next((kind for kind in reversed(BOOK_FORMATS) if f"*{kind})" in chosen), suffix))
            if spellings and dialogs.confirm(
                    self, "Писать имена одинаково?", "В книгах одно имя написано по-разному: " + ", ".join(f"«{old}» и «{new}»" for old, new in list(spellings.items())[:10])
                    + ". Писать везде как во втором случае, так они встречаются чаще?", "Писать одинаково", "Оставить как есть"):
                book = renamed(book, Renames(spellings))
            russian, chinese = without_original(book)
            if chinese and dialogs.confirm(self, "Оставить только перевод?", f"Книга двуязычная: абзацев на китайском {chinese}. Убрать их из нового файла?", "Только перевод", "На двух языках"):
                book = russian
            clean, gone = without_site_lines(book)
            tidy, untidy = awaited(self, "Проверка тире, кавычек и опечаток…", lambda: tidied(clean))
            if untidy + len(gone) >= UNTIDY and dialogs.confirm(
                    self, "Привести книгу в порядок?", f"Абзацев, где тире, кавычки или пробелы набраны не по-русски либо фраза разорвана посередине: {untidy}. "
                    + (f"Строк сайта вроде «{gone[0][:60]}»: {len(gone)}. " if gone else "") + ("Исправить абзацы и убрать строки сайта в новом файле?" if gone else "Исправить их в новом файле?") + " Слова останутся прежними.", "Исправить", "Оставить как есть"):
                book = tidy
            amount = chapters_in(book)
            apart = amount > MANY_CHAPTERS and book_suffix(target) in (".epub", ".fb2", ".fb2.zip") and dialogs.confirm(
                self, "Разделить книгу?", f"В книге {amount} глав, и многие читалки открывают такую с трудом. Сохранить её файлами по {CHAPTERS_APART} глав?", "Разделить", "Одним файлом")
            files = files_of(book, target, CHAPTERS_APART if apart else None)
            paths = [path for path, _ in files]
            validate_job_paths(books, None, paths, force=True)
            force = any(path.exists() or path.is_symlink() for path in paths)
            if force and not dialogs._confirm_replace(self, "Заменить файл?" if len(paths) == 1 else "Заменить файлы?", "\n".join(map(str, paths[:10]))):
                return
            write_outputs(files, force=force)
        except Stopped:
            self.status.setText("Остановлено, файл не сохранён.")
            return
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось соединить книги. {describe(exc)}")
            return
        if apart:
            self.status.setText(f"Книга «{book.title}» сохранена файлами: {len(paths)}, от {paths[0].name} до {paths[-1].name}")
            return
        if len(books) == 1:
            self.status.setText(f"Книга сохранена · {target.name}")
            return
        self.status.setText(f"Книга «{book.title}» собрана из файлов: {', '.join(path.name for path in books)} · {target.name}")

    def _map_path(self):
        value = self.txt_map.text().strip()
        return self._beside_book(value) if value and Path(self.source.text().strip()).suffix.lower() == ".txt" else None

    def _edit_txt_map(self):
        source = Path(self.source.text().strip())
        encoding = self.encoding.text().strip() or None
        old_map = self._map_path()
        # A map path typed for a map not made yet is where the new map is saved; there is nothing to read from it.
        read_map = old_map if old_map is not None and (old_map.exists() or old_map.is_symlink()) else None
        stale = None

        def save(anchors):
            filename, _ = QFileDialog.getSaveFileName(
                dialog, "Сохранить карту", str(old_map or source.with_suffix(".chapters.json")), "JSON (*.json)",
                options=QFileDialog.Option.DontConfirmOverwrite)
            if not filename:
                return None
            path = Path(filename)
            if not path.suffix:
                path = path.with_suffix(".json")
            if path.suffix.lower() != ".json":
                raise ValueError("Для карты TXT укажите путь с расширением .json.")
            protected = self._protected_inputs()
            if old_map is not None and path.absolute() == old_map.absolute():
                protected = [item for item in protected if item.absolute() != old_map.absolute()]
            for control in (self.glossary, self.save_glossary, self.series, self.output):
                if value := control.text().strip():
                    protected.append(self._beside_book(value))
            validate_job_paths(protected, None, [path], force=True)
            force = path.exists() or path.is_symlink()
            if force and not dialogs._confirm_replace(dialog, "Заменить карту?", str(path)):
                return None
            if revision != chapter_revision(source, encoding, read_map):
                raise ValueError("Книга или карта изменилась. Откройте редактор заново.")
            content = document.map_content(anchors)
            write_outputs([(path, lambda target: target.write_text(content, encoding="utf-8"))], force)
            return path

        try:
            # Reading and decoding a large TXT takes a moment; show that the window is busy rather than frozen.
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                revision = chapter_revision(source, encoding, read_map)
                document = read_txt_document(source, encoding)
                anchors = None
                if read_map is not None:
                    try:
                        anchors = document.load_map(read_map)
                    except StaleTxtMap as exc:
                        # The book changed after the map was made; the editor starts over from the headings.
                        stale = exc
                if anchors is None:
                    anchors = txt_auto_titles(document.lines)
                dialog = TxtMapEditor(document, anchors, self, source=source, save=save)
            finally:
                QApplication.restoreOverrideCursor()
        except (ValueError, OSError, LookupError, RecursionError) as exc:
            self.status.setText(f"Не удалось подготовить карту TXT. {describe(exc)}")
            return
        if stale is not None:
            self.status.setText(f"{describe(stale)} Границы найдены заново по заголовкам; сохраните новую карту.")
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.saved_path is None:
                return
            path = dialog.saved_path
        finally:
            dialog.deleteLater()
        self.txt_map.setText(str(path))
        self._invalidate_plan()
        self.status.setText(f"Карта сохранена · {path}")
        if self.operation.currentData() == "sample":
            self.start("chapters")

    def _set_chapters(self, entries, revision: str | None = None):
        selected = self.chapter.currentData() if revision == self.chapter_revision else None
        if revision != self.chapter_revision:
            self._invalidate_plan()
        self.chapter_entries = entries
        self.chapter_revision = revision
        self._filter_chapters(selected=selected)

    def _filter_chapters(self, *, selected=..., caption=None):
        if selected is ...:
            selected = self.chapter.currentData()
        if caption is None:
            caption = self.chapter.currentText()
        query = self.chapter_search.text().strip().casefold()
        matches = [entry for entry in self.chapter_entries if chapter_matches(entry, query)]
        rows = [("По пакетам", None, None)]
        index = 0
        for entry in matches:
            number = entry["number"]
            rows.append((f"{number}. {entry['title']}", number, f"Блоков: {entry['units']}"))
            if number == selected:
                index = len(rows) - 1
        if selected is not None and index == 0:
            label = f"Выбрано глав: {len(selected)}" if isinstance(selected, tuple) else caption
            index = len(rows)
            rows.append((label, selected, None))
        blocked = self.chapter.blockSignals(True)
        try:
            self.chapter_model.set_rows(rows)
            self.chapter.setCurrentIndex(index)
        finally:
            self.chapter.blockSignals(blocked)
        self._show_chapter_count(len(matches))
        self.chapter.setEnabled(self.operation.currentData() == "sample" and self.chapter.count() > 1)

    def _select_search_match(self):
        if not self.matching_chapters:
            return
        self.chapter.setFocus()
        if self.matching_chapters == 1:
            self.chapter.setCurrentIndex(1)
        else:
            self.chapter.showPopup()

    def _show_chapter_count(self, visible=None):
        if visible is not None:
            self.matching_chapters = visible
        selected = self.chapter.currentData()
        labels = [f"Совпадений {self.matching_chapters} из {len(self.chapter_entries)}"]
        if isinstance(selected, int):
            entry = next((entry for entry in self.chapter_entries if entry["number"] == selected), None)
            if entry:
                labels.append(f"запись {selected} · блоков {entry['units']}")
        elif isinstance(selected, tuple):
            labels.append(f"выбрано {len(selected)}")
        self.chapter_count.setText(" · ".join(labels))

    def _pick_chapters(self):
        if not self._chapter_is_current(Path(self.source.text().strip())):
            return
        selected = self.chapter.currentData()
        numbers = set(selected) if isinstance(selected, tuple) else {selected}
        dialog = ChapterPicker(self.chapter_entries, numbers, self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                selection = dialog.selection()
                selected = selection if len(selection) > 1 else selection[0] if selection else None
                caption = next((f"{entry['number']}. {entry['title']}" for entry in self.chapter_entries
                                if entry["number"] == selected), "")
                self._filter_chapters(selected=selected, caption=caption)
                self._update_form()
                self._invalidate_plan()
        finally:
            dialog.deleteLater()

    def _chapter_is_current(self, source: Path) -> bool:
        try:
            encoding = (self.encoding.text().strip() or None) if source.suffix.lower() == ".txt" else None
            if self.chapter_revision == chapter_revision(source, encoding, self._map_path()):
                return True
        except OSError as exc:
            self.status.setText(f"Не удалось проверить выбранную главу. {describe(exc)}")
            return False
        self.status.setText("Выбор главы устарел. Загрузите оглавление заново и выберите главу.")
        return False

    def _result_selection(self, selection):
        source, operation, chapter, _ = selection
        if operation == "sample":
            if Path(source).suffix.lower() == ".txt":
                selection += (self.encoding.text().strip(),)
            if chapter is None:
                selection += (None if self.spread.isChecked() else self.start_batch.value(), self.batches.value(), self.batch_size.value())
        return selection

    def _take_pending_review(self):
        rows = self.pending_review
        if rows is not None:
            self.destroyed.disconnect(rows.close)
            self.pending_review = None
        return rows

    def _clear_source_results(self):
        # Asked for one run of one book: another book's kept drafts would be requested again unasked.
        self.retry_kept_drafts.setChecked(False)
        # So was the number of chapters: the next book is another length.
        self.until.setValue(0)
        self.first.setValue(1)
        if self.job_action != "doctor":
            # Discard this worker's view data even if the reader returns to its source before it exits.
            self.job_matches_source = False
        if (rows := self._take_pending_review()) is not None:
            rows.close()
        self.pending_sample = []
        self.collected_glossary = {}
        # Spellings of the glossaries the runs read: the user's own terms, not ones the runs collected.
        self.user_terms = set()
        self.job_events.clear()
        self.taken_chapters = None
        self.last_output = self.last_output_selection = None
        self.preview.set_pairs(None, [])
        self.review_summary.set_report(None, None)
        self._leave_edits()
        self.reading.set_pairs([])
        self.run_summary.clear()
        self.plan_timer.stop()
        self.plan_inputs = None
        # The new book has not been estimated yet, so an earlier book's estimate is not "stale" but absent.
        self.plan_summary.setPlainText(PLAN_EMPTY)
        self.plan_text = ""
        self.results.setCurrentWidget(self.log)
        if self.process is not None and not self.job_matches_source:
            self.status.setText(PREVIOUS_BOOK_RUNNING)
        elif (source := self.source.text().strip()) and _wants_text(Path(source)):
            self.status.setText("Нажмите Enter: книга сохранится в TXT, и переводиться будет он.")
        elif source:
            self.status.setText("Выберите действие для текущей книги.")
        else:
            self.status.setText("Выберите книгу: TXT, EPUB, FB2, Word, PDF или Kindle.")

    def _renamed_names(self, source: Path) -> list[tuple[str, str]]:
        """What this book's cache renames already."""
        try:
            typed = self.cache.text().strip()
            state = state_for_reading(self._beside_book(typed) if typed else default_state_path(source))
            if not state.is_file():
                return []
            with open_state_readonly(state, timeout=0.2) as db:
                return sorted(Renames.stored(db).pairs.items())
        except (OSError, ValueError, sqlite3.Error):
            return []

    def _offer_rename(self, pairs) -> None:
        """Fill «Заменить имя» with the names in an unusual spelling: 陈伟 «Чен Вей», usually «Чэнь Вэй»."""
        offered = self.offered_renames if self.old_name.text() == "; ".join(self.offered_renames) else {}
        if self.old_name.text().strip() and not offered:
            # The user is typing a name of their own.
            return
        with suppress(TypeError, ValueError):
            for (term, written), (other, usual) in pairs or ():
                if term == other:
                    with suppress(ValueError):
                        offered.update([parse_rename(f"{written}={usual}")])
        self.offered_renames = offered
        self.old_name.setText("; ".join(offered))
        self.new_name.setText("; ".join(offered.values()))

    def _series_of(self, source: str) -> str:
        """The file of names that an earlier run had for another volume: «Книга 1.epub» beside «Книга 2.epub»."""
        book = Path(source)
        if not source or not book.is_file():
            return ""
        for record in self._history():
            series, other = record.get("series"), Path(record["source"])
            if (isinstance(series, str) and series and "\x00" not in series and other.parent == book.parent and other != book
                    and _VOLUME.sub("", other.stem) == _VOLUME.sub("", book.stem) and Path(series).is_file()):
                return series
        return ""

    def _renames(self) -> list[str]:
        """The pairs for --rename. Several names are parted by a semicolon in both fields; none on the right takes them back."""
        old = [name.strip() for name in self.old_name.text().split(";") if name.strip()] or [""]
        new = [name.strip() for name in self.new_name.text().split(";") if name.strip()] or [""] * len(old)
        if len(old) != len(new):
            raise ValueError(f"Имён в книге {len(old)}, а новых {len(new)}. Разделяйте имена точкой с запятой, в том же порядке.")
        return [f"{name}={other}" for name, other in zip(old, new)]

    def _update_fix(self) -> None:
        undo, listed = self.fix_undo.isChecked(), bool(self.fix_file.text().strip())
        self.fix_phrase.setDisabled(listed)
        self.fix_undo.setDisabled(listed)
        self.fix_text.setDisabled(listed or undo)
        self.fix_remark.setDisabled(listed or undo or bool(self.fix_text.toPlainText().strip()))

    def _show_book(self, table: Path) -> None:
        """Fill the tab «Чтение» with the book that the run has written, if it has written one."""
        if table.is_file():
            try:
                before, pairs = self.reading.pairs, read_pairs(table)
                opened = not before
                self.reading.set_pairs(pairs, keep_place=True)
                if before and self.job_action in ("translate", "read") and pairs != before:
                    self.reading.earlier = before
                self.reading_book = self.source.text().strip()
                self.reading.restore(self.left_edits.pop(self.reading_book, []))
                if opened:
                    self.reading.go_back_to(self.left_places.get(self.reading_book, 0))
            except (OSError, ValueError, csv.Error):
                self.reading.set_pairs([])

    def _offer_worn(self) -> None:
        event = self.job_events.get("worn_phrases", {})
        self.reading.set_worn([(str(phrase["text"]), int(phrase["count"])) for phrase in event.get("phrases", [])])

    def _mark_doubts(self) -> None:
        """Show in the tab «Чтение» the places that the proofreading of this book asks to look at."""
        rows = self.review_summary.items
        self.reading.set_doubts([(doubt.original, doubt.reason, doubt.remark) for doubt in rows.mendable.values()] if rows is not None else [])

    def _stored_edits(self) -> dict[str, list[tuple[str, str]]]:
        try:
            stored = json.loads(str(self.preferences.value("readingEdits", "{}")))
            return {str(book): [(str(original), str(text)) for original, text in wishes] for book, wishes in stored.items()}
        except (ValueError, TypeError, AttributeError):
            return {}

    def _stored_places(self) -> dict[str, int]:
        try:
            stored = json.loads(str(self.preferences.value("readingPlaces", "{}")))
            return {str(book): int(place) for book, place in stored.items()}
        except (ValueError, TypeError, AttributeError):
            return {}

    def _leave_edits(self) -> None:
        """Keep the edits that are not in the book yet, and the place where the reader stopped, until the book is opened again."""
        if self.reading.pairs:
            self.left_places.pop(self.reading_book, None)
            if place := self.reading.top():
                self.left_places[self.reading_book] = place
        if wishes := self.reading.wishes():
            self.left_edits[self.reading_book] = wishes

    def _apply_edits(self) -> None:
        """Put the texts typed in the tab «Чтение» into the book, all in one run and without a request."""
        wishes = [Wish(original, text=text) for original, text in self.reading.wishes()]
        if self.process is not None or not wishes:
            return
        path = self._fix_list("edits.txt")
        try:
            path.unlink(missing_ok=True)
            write_outputs([(path, lambda target: write_list(target, wishes))], force=False)
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось сохранить правки. {describe(exc)}")
            return
        self._start_fix_list(path)

    def _take_back(self) -> None:
        """Return the chosen paragraph of the tab «Чтение» to the translation that a fix has replaced."""
        phrase = self.reading.original()
        if self.process is None and phrase:
            self._prepare_fix(phrase)
            self.fix_undo.setChecked(True)
            self.start("fix")

    def _fix_list(self, name: str) -> Path:
        """A file for the fixes of one run."""
        if self.fix_lists is None:
            self.fix_lists = TemporaryDirectory(prefix="ai-translator-fix-", ignore_cleanup_errors=True)
            self.destroyed.connect(self.fix_lists.cleanup)
        return Path(self.fix_lists.name, name).resolve()

    def _start_fix_list(self, path: Path, *, start: bool = True) -> None:
        self.operation.setCurrentIndex(self.operation.findData("fix"))
        self.fix_undo.setChecked(False)
        self.fix_phrase.clear()
        self.fix_remark.clear()
        self.fix_text.clear()
        self.fix_file.setText(str(path))
        self._show_options(0)
        if start:
            self.start("fix")

    def _read_reviewed(self) -> None:
        """Show the paragraph of a proofreading row in the book, among its neighbours."""
        excerpt = self.review_summary.excerpt()
        if not excerpt:
            return
        if self.reading.show_original(excerpt):
            self.results.setCurrentWidget(self.reading)
        else:
            self.status.setText("Этого места нет во вкладке «Чтение»: нажмите там «Открыть переведённую книгу».")

    def _fix_reviewed(self) -> None:
        self._prepare_fix(self.review_summary.excerpt(), self.review_summary.remark())

    def _prepare_fix(self, excerpt: str, remark: str = "") -> None:
        """Prepare the fix of a paragraph from the proofreading report or the book; the user adds a remark and starts it."""
        if self.process is not None or not excerpt:
            return
        self.operation.setCurrentIndex(self.operation.findData("fix"))
        self.fix_undo.setChecked(False)
        self.fix_file.clear()
        self.fix_phrase.setText(excerpt)
        self.fix_remark.setText(remark)
        self.fix_text.clear()
        self._show_options(0)
        self.fix_remark.setFocus()
        self.status.setText("Проверьте замечание для модели и нажмите «Исправить абзац»." if remark
                            else "Добавьте замечание, если нужно, и нажмите «Исправить абзац».")

    def _show_sample_size(self) -> None:
        """How much text the chosen number of batches is."""
        size = f"{self.batches.value() * self.batch_size.value():,}".replace(",", " ")
        self.batches.setSuffix(f" · до {size} иероглифов")

    def _formats_offered(self) -> bool:
        """Whether the current action writes a book that may have another format than its original."""
        source = self.source.text().strip()
        return self.operation.currentData() in BOOK_ACTIONS and len(output_suffixes(Path(source))) > 1

    def _cover_wanted(self) -> bool:
        """Whether the run makes a book of another format, which may get another cover and title."""
        return self._formats_offered() and self.book_format.currentData() not in (".txt", ".zip", self.format_of)

    def _suggested_output(self, source: Path, action: str, chapter) -> Path:
        book_format = (self.book_format.currentData()
                       if action in BOOK_ACTIONS and book_suffix(source) == self.format_of else None)
        # The corrected paragraph goes into the translated book itself.
        return default_output(source, "translate" if action in ("fix", "rename") else action, chapter=chapter, book_format=book_format,
                              bilingual=self.bilingual.isChecked(), until=self.until.value() or None if action != "sample" else None,
                              first=self.first.value() if action != "sample" else 1)

    def _show_output_format(self, text: str) -> None:
        """A typed path names the format itself."""
        index = self.book_format.findData(book_suffix(Path(text.strip())))
        if index >= 0 and self._formats_offered():
            self.book_format.setCurrentIndex(index)

    def _format_chosen(self) -> None:
        extension = self.book_format.currentData()
        if self.format_of == ".txt":
            self.preferences.setValue("bookFormat", extension)
        typed = self.output.text().strip()
        if typed and (old := book_suffix(Path(typed))) in output_suffixes(Path("book.txt")):
            self.output.setText(typed[:-len(old)] + extension)
        self._update_form()

    def _update_form(self):
        operation = self.operation.currentData()
        source = self.source.text().strip()
        if is_book(Path(source)) and (own := book_suffix(Path(source))) != self.format_of:
            # A TXT gets the format chosen for the last one, and other books keep their own unless told otherwise.
            self.format_of = own
            self.book_format.setCurrentIndex(max(0, self.book_format.findData(self.preferences.value("bookFormat", ".txt") if own == ".txt" else own)))
        if self.output_selection is not None and source != self.output_selection[0]:
            self._clear_source_results()
            previous_source = self.output_selection[0]
            if previous_source:
                self.glossary_paths[previous_source] = (self.glossary.text(), self.save_glossary.text(), self.series.text())
            if previous_source or source in self.glossary_paths:
                glossary, export, series = self.glossary_paths.get(source, ("", "", ""))
                self.series.setText(series)
                self.glossary.setText(glossary)
                self.save_glossary.setText(export)
            if source not in self.glossary_paths and not self.series.text().strip():
                self.series.setText(self._series_of(source))
            # A TXT encoding belongs to one book: keep it for that book and restore it when the reader returns.
            # The TXT map and the cache file belong to one book too: fixing a typo in the path keeps them.
            if previous_source:
                self.encodings[previous_source] = self.encoding.text()
                self.book_files[previous_source] = (self.txt_map.text(), self.cache.text(), self.ready.text())
            # Paths typed before the first book was chosen are kept for it, as the glossary is.
            if previous_source or source in self.book_files:
                txt_map, cache, ready = self.book_files.get(source, ("", "", ""))
            else:
                txt_map, cache, ready = self.txt_map.text(), self.cache.text(), self.ready.text()
            encoding = (self.encodings.get(source, "") if previous_source or source in self.encodings
                        else self.encoding.text())
            for field, value in ((self.txt_map, txt_map), (self.encoding, encoding)):
                blocked = field.blockSignals(True)
                field.setText(value)
                field.blockSignals(blocked)
            self.chapter_search.clear()
            self._set_chapters(())
            self.cache.setText(cache)
            self.ready.setText(ready)
            # The next book has another cover.
            for described in (self.cover, self.title, self.author):
                described.clear()
        chapter = self.chapter.currentData() if operation == "sample" else None
        selection = (source, operation, chapter, self.chapter_revision if chapter is not None else None)
        result_selection = self._result_selection(selection)
        # Looking at another action keeps the sample: it is dropped only when the sample's own settings change.
        if (self.last_output_selection and self.last_output_selection[1] == "sample" and operation == "sample"
                and result_selection != self.last_output_selection):
            self.preview.set_pairs(None, [])
            self.last_output = self.last_output_selection = None
        if selection != self.output_selection:
            if self.output_selection is not None and self.output.text().strip():
                self.output_paths[self.output_selection] = self.output.text()
            else:
                self.output_paths.pop(self.output_selection, None)
            self.output_selection = selection
            self.output.setText(self.output_paths.get(selection, ""))
        valid = is_book(Path(source))
        self.form.setRowVisible(self.book_format, self._formats_offered())
        for row in (self.cover_row, self.title, self.author):
            self.form.setRowVisible(row, self._cover_wanted())
        for control in (self.book_heading, self.bilingual, self.name_list, self.footnotes):
            self.form.setRowVisible(control, operation in BOOK_ACTIONS)
        for control in (self.first, self.until):
            self.form.setRowVisible(control, operation != "sample")
        self.form.setRowVisible(self.ready_row, operation in BOOK_ACTIONS)
        self.form.setRowVisible(self.edit_ready, operation in BOOK_ACTIONS and self.edit.isChecked() and bool(self.ready.text().strip()))
        for control in (self.fix_phrase, self.fix_remark, self.fix_text, self.fix_undo, self.fix_file_row, self.save_fixes):
            self.form.setRowVisible(control, operation == "fix")
        for control in (self.old_name, self.new_name):
            self.form.setRowVisible(control, operation == "rename")
        renamed = self._renamed_names(Path(source)) if operation == "rename" and valid and self.process is None else []
        self.renamed.setText("Уже заменены: " + "; ".join(f"«{old}» → «{new}»" for old, new in renamed) + ".")
        self.form.setRowVisible(self.renamed, bool(renamed))
        for control in (self.chapter_row, self.chapter_actions, self.batches, self.start_batch, self.spread):
            self.form.setRowVisible(control, operation == "sample")
        for control in (self.chapter_search, self.chapter_count):
            self.form.setRowVisible(control, operation == "sample" and bool(self.chapter_entries))
        self.form.setRowVisible(self.proofreading, operation in ("translate", "sample"))
        self.form.setRowVisible(self.mend, operation == "translate")
        self.form.setRowVisible(self.mend_doubts, operation == "translate")
        self.output.setPlaceholderText(str(self._suggested_output(Path(source), operation, chapter))
                                       if valid else "Рядом с исходником")
        is_txt = Path(source).suffix.lower() == ".txt"
        self.encoding.setEnabled(is_txt)
        for control in (self.text_heading, self.encoding, self.txt_map_row, self.txt_map_editor):
            self.form.setRowVisible(control, is_txt)
        self.txt_map.setEnabled(is_txt)
        self.txt_map_editor.setEnabled(is_txt and self.process is None)
        self.proofreading.setEnabled(operation in ("translate", "sample"))
        self.mend.setEnabled(operation == "translate" and self.proofreading.isChecked())
        self.mend_doubts.setEnabled(self.mend.isEnabled() and self.mend.isChecked())
        self.chapter_search.setEnabled(operation == "sample" and bool(self.chapter_entries))
        self.chapter_multiple.setEnabled(operation == "sample" and bool(self.chapter_entries))
        self.chapter_boundaries.setEnabled(valid and operation == "sample" and self.process is None)
        self._show_chapter_count()
        self.preview.set_busy(self.process is not None)
        self.chapter.setEnabled(operation == "sample" and self.chapter.count() > 1)
        self.load_chapters.setEnabled(valid and operation == "sample" and self.process is None)
        self.batches.setEnabled(operation == "sample" and chapter is None)
        self.spread.setEnabled(operation == "sample" and chapter is None)
        self.start_batch.setEnabled(self.spread.isEnabled() and not self.spread.isChecked())
        self.edit.setEnabled(operation != "glossary")
        self.review_edits.setEnabled(operation != "glossary" and self.edit.isChecked())
        self.repair_review.setEnabled(self.review_edits.isEnabled() and self.review_edits.isChecked())
        self.retry_kept_drafts.setEnabled(operation not in ("glossary", *CACHED_ACTIONS) and self.edit.isChecked())
        package = "каждый пакет" if self.repair_review.isEnabled() and self.repair_review.isChecked() else "пакет с изменениями"
        self.review_edits.setToolTip(f"Без кеша обычно нужен один запрос на {package}. При ошибке возможен повтор.")
        self.auto_glossary.setEnabled(operation != "glossary")
        self.character_notes.setEnabled(operation == "glossary" or self.auto_glossary.isChecked())
        self.leave_failed.setEnabled(operation != "glossary")
        self.save_glossary.setEnabled(operation not in ("glossary", *CACHED_ACTIONS))
        self.save_fixes.setEnabled(valid and self.process is None)
        self.run.setText(OPERATIONS[operation])
        self.run.setEnabled(valid and self.process is None)
        self.inspect.setEnabled(valid and self.process is None)
        self.check_login.setEnabled(self.process is None)
        made_by = self.last_output_selection
        # The same file is translated, then fixed and has its names replaced.
        same_book = made_by is not None and made_by[0] == source and {made_by[1], operation} <= {"translate", "fix", "rename"}
        result_available = self.last_output is not None and (same_book or result_selection == made_by)
        self.open_result.setEnabled(result_available and self.process is None)
        self.open_result.setToolTip(str(self.last_output) if result_available else "")
        taken, total, step = self.taken_chapters or (0, 0, 0)
        offered = (result_available and self.process is None and operation == "translate" and taken < total and self.until.value() == taken)
        if offered:
            self.following.setText("Перевести остальное" if taken + step >= total else f"Перевести ещё глав: {step}")
        self.following.setVisible(offered)

    def _show_queue(self) -> None:
        names = [path.name for path in self.queue]
        more = f" и ещё {len(names) - QUEUE_SHOWN}" if len(names) > QUEUE_SHOWN else ""
        self.queue_label.setText("\n".join(names[:QUEUE_SHOWN]) + more)
        self.queue_label.setToolTip("\n".join(names))
        self.queue_clear.setText(f"Убрать очередь · книг: {len(names)}")
        for row in (self.queue_clear, self.queue_label):
            self.form.setRowVisible(row, bool(names))

    def _clear_queue(self) -> None:
        self.queue.clear()
        self._show_queue()

    def _queue_books(self, books: list[Path]) -> None:
        """Let the books be translated after this one, each once."""
        known = {self.source.text().strip(), *map(str, self.queue)}
        self.queue += [path for path in dict.fromkeys(books) if str(path) not in known]
        self._show_queue()
        advice = "" if self.series.text().strip() else " Если это тома одной серии, укажите файл в поле «Имена серии»."
        self.status.setText(f"В очереди книг: {len(self.queue)}. Они переведутся по одной после этой, с теми же настройками.{advice}"
                            if self.queue else "Эта книга уже выбрана.")

    def _next_book(self) -> None:
        """Start the translation of the next book of the queue that has none yet."""
        glossary, series = self.glossary.text(), self.series.text()
        while self.queue and self.process is None:
            source = self.queue.pop(0)
            self._show_queue()
            if not source.is_file():
                self.log.appendPlainText(f"Пропущена книга из очереди, файл не найден: {source}")
                self.queue_done.append((source.name, False))
                continue
            self.source.setText(str(source))
            # The volumes of one series share the names.
            for field, value in ((self.glossary, glossary), (self.series, series)):
                if value and not field.text().strip():
                    field.setText(value)
            typed = self.output.text().strip()
            output = Path(typed) if typed else self._suggested_output(source, "translate", None)
            if output.exists():
                # A question about replacing the file would hold the queue all night.
                self.log.appendPlainText(f"Пропущена книга из очереди, перевод уже есть: {output}")
                self.queue_done.append((source.name, True))
                continue
            state = Path(self.cache.text().strip() or default_state_path(source))
            budget = self._refresh_budget(state)
            if self.queue_limit is not None and (budget is None or budget[1] is None):
                # The limit is stored with each book, and the next one must not spend without it.
                self.total_budget.setValue(self.queue_limit)
                self.total_budget_mode.setCurrentIndex(1)
            self.start("translate")
            if self.process is None:
                self.log.appendPlainText(f"Не удалось начать книгу из очереди: {source}. {self.status.text()}")
                self.queue_done.append((source.name, False))
        if self.process is None and self.queue_done:
            ready = sum(done for _, done in self.queue_done)
            failed = ", ".join(name for name, done in self.queue_done if not done)
            self.status.setText(f"Очередь закончена. Готовых книг: {ready} из {len(self.queue_done)}."
                                + (f" Не переведены: {failed}. Причины в журнале." if failed else ""))
            if len(self.queue_doubts) > 1:
                listed = "\n".join(f"{name}: {doubts}" for name, doubts in self.queue_doubts.items())
                self.log.appendPlainText(f"Мест, которые стоит проверить:\n{listed}\nВычитку книги можно открыть снова: восстановите "
                                         "её запуск в «Недавние…» и переведите ещё раз. Новых запросов не будет.")
            self.queue_done, self.queue_doubts = [], {}

    def _continue_queue(self, success: bool) -> None:
        """After a translation go on with the queue, unless the reason of a failure would stop the next book too."""
        if self.job_action != "translate" or not self.queue and not self.queue_done:
            return
        event = self.worker_failure
        if self.cancel_requested or self.close_when_finished or event is not None and (
                event.get("event") != "error" or event.get("option") == "--wait-for-limit"):
            if self.queue:
                self.status.setText(f"{self.status.text()} Очередь ждёт, книг в ней: {len(self.queue)}.")
            return
        self.queue_done.append((self.job_book, success))
        if success and type(doubts := self.job_events.get("proofreading", {}).get("doubts")) is int:
            self.queue_doubts[self.job_book] = doubts
        if (budget := self.job_events.get("request_budget")) is not None:
            self.queue_limit = budget.get("ceiling")
        if not success:
            self.log.appendPlainText(f"Книга не переведена: {self.job_book}. {self.worker_error}")
        QTimer.singleShot(0, self, self._next_book)

    def dragEnterEvent(self, event):
        # Accept any local file so that a drop of an unsupported one can be explained instead of silently refused.
        if (self.process is None or self.job_action == "translate") and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        files = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        books = [path for path in files if path.is_file() and is_book(path)]
        if self.process is not None:
            if self.job_action != "translate" or not books:
                event.ignore()
                return
            event.acceptProposedAction()
            self._queue_books(books)
            return
        if self._open_files(files):
            event.acceptProposedAction()
        else:
            event.ignore()

    def _open_files(self, files: list[Path]) -> bool:
        """Take the books that were dropped, typed or named on the command line; a document or a folder becomes a TXT first."""
        books = [path for path in files if path.is_file() and is_book(path)]
        if books:
            # The dialog about the name of a joined book must not hold the file manager in the middle of its drop.
            if self._are_chapters(books):
                QTimer.singleShot(0, lambda: self._join_chapters(books))
            else:
                self._choose_books(books)
            return True
        if pages := [path for path in files if path.is_file() and path.suffix.lower() in PAGE_SUFFIXES]:
            QTimer.singleShot(0, lambda: self._join_chapters(pages))
            return True
        if files and (files[0].is_dir() or is_archive(files[0])):
            QTimer.singleShot(0, lambda: self._open_folder(files[0].resolve()))
            return True
        self.status.setText(unsupported_format(files[0]) if files and files[0].is_file()
                            else f"Файл не найден: {files[0]}" if files and not files[0].exists()
                            else "Перетащите книгу: TXT, EPUB, FB2, Word, PDF или Kindle.")
        return False

    def _plain_path(self, field: QLineEdit, shown: str) -> None:
        """A path copied from a file manager may come in quotation marks or as an address: file:///home/…"""
        text = shown.strip()
        bare = text[1:-1] if len(text) > 2 and text[0] == text[-1] and text[0] in "\"'" else text
        if bare.startswith("file://"):
            bare = QUrl(bare).toLocalFile() or bare
        if bare != text and Path(bare).is_absolute():
            field.setText(bare)

    def _open_typed(self) -> None:
        """Enter in the field of the book opens what the button does not: a document, a folder, an archive."""
        path = Path(self.source.text().strip()).expanduser()
        if self.process is None and self.source.text().strip() and not (is_book(path) and path.is_file()):
            self._open_files([path])

    def open_named(self, name: str) -> None:
        """The book that the command line or a file manager has given."""
        path = Path(name)
        if is_book(path):
            self.source.setText(str(path))
        else:
            self._open_files([path])

    @staticmethod
    def _are_chapters(books: list[Path]) -> bool:
        """Several TXT files of one folder are the chapters of a book rather than books of their own."""
        if len(books) < 2 or any(path.suffix.lower() != ".txt" for path in books) or len({path.parent for path in books}) > 1:
            return False
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return not whole_books(books)
        finally:
            QApplication.restoreOverrideCursor()

    def _choose_books(self, books: list[Path]) -> None:
        """Take the first book and let the others wait for it."""
        self._show_options(0)
        self.source.setText(str(books[0]))
        self.source.setFocus()
        if len(books) > 1:
            self._queue_books(books[1:])

    def _browse_books(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "Исходная книга", self._browse_start(self.source), FORMATS)
        if not names:
            return
        self.preferences.setValue("lastDirectory", str(Path(names[0]).parent))
        books = [Path(name) for name in names]
        if not all(map(is_book, books)):
            if is_archive(books[0]):
                self._join_folder(books[0].resolve())
            elif pages := [path for path in books if path.suffix.lower() in PAGE_SUFFIXES]:
                self._join_chapters(pages)
            else:
                self.status.setText(unsupported_format(books[0]))
        elif self._are_chapters(books):
            self._join_chapters(books)
        else:
            self._choose_books(books)

    def _join_chapters(self, chapters: list[Path]) -> None:
        """Make one TXT of the dropped files. They may lie among other downloads, so the user names the book."""
        folder = chapters[0].parent
        filename, _ = QFileDialog.getSaveFileName(
            self, f"Собрать одну книгу из файлов: {len(chapters)}" if len(chapters) > 1 else "Сохранить книгу в TXT", str(joined_name(chapters[0] if len(chapters) == 1 else folder)), "Текст (*.txt)",
            options=QFileDialog.Option.DontConfirmOverwrite)
        if not filename:
            self.status.setText("Файлы не собраны. Чтобы перевести одну книгу, перетащите только её файл.")
            return
        target = Path(filename)
        self._join_folder(folder, chapters, target if target.suffix else target.with_suffix(".txt"))

    def _paste_text(self, shown: str) -> None:
        """Chinese text pasted into the field of the book becomes a TXT book. A path to a book stays what it is."""
        text = QGuiApplication.clipboard().text().replace("\r\n", "\n").replace("\r", "\n").strip()
        if len(HAN.findall(text)) < PASTED_LEAST or "\n" not in text and Path(text).suffix.lower() in (".txt", ".epub", ".fb2", ".zip") \
                or text.split("\n", 1)[0].strip() not in shown:
            return
        self.source.undo()
        if self.process is None:
            # The dialog must not run inside the signal of the field.
            QTimer.singleShot(0, self, lambda: self._save_pasted(text))

    def _save_pasted(self, text: str) -> None:
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", text.split("\n", 1)[0]).strip(" .\u3000")[:PASTED_NAME] or "Текст"
        folder = Path(self._browse_start(self.source) or Path.home())
        if not folder.is_dir():
            folder = folder.parent
        filename, _ = QFileDialog.getSaveFileName(self, "Сохранить вставленный текст как книгу", str(folder / f"{name}.txt"), "Текст (*.txt)",
                                                  options=QFileDialog.Option.DontConfirmOverwrite)
        if not filename:
            return
        target = Path(filename)
        if target.suffix.lower() != ".txt":
            target = target.with_name(f"{target.name}.txt")
        try:
            validate_job_paths([], None, [target], force=True)
            force = target.exists() or target.is_symlink()
            if force and not dialogs._confirm_replace(self, "Заменить файл?", str(target)):
                return
            write_outputs([(target, lambda path: _write_text(path, f"{text}\n"))], force=force)
        except (ValueError, OSError) as exc:
            self.status.setText(window_words(f"Не удалось сохранить текст. {describe(exc)}"))
            return
        self.preferences.setValue("lastDirectory", str(target.parent))
        self._show_options(0)
        self.source.setText(str(target))
        self.status.setText(f"Текст сохранён и выбран: {target.name}")

    def _open_folder(self, folder: Path) -> None:
        """A dropped folder or archive holds either the chapters of a book or several books, which are translated in turn."""
        try:
            found = [] if is_archive(folder) else sorted(
                path for path in folder.rglob("*") if path.is_file() and is_book(path)
                and not any(part.startswith(".") for part in path.relative_to(folder).parts))
        except OSError:
            found = []
        if found and (not any(path.suffix.lower() == ".txt" for path in found) or whole_books(found)):
            self._choose_books(found)
            if len(found) == 1:
                self.status.setText(f"Книга выбрана из папки: {found[0].name}")
        else:
            self._join_folder(folder)

    def _join_folder(self, folder: Path, only: list[Path] | None = None, target: Path | None = None) -> None:
        """Make one TXT of a dropped folder where every chapter is a file, and choose it as the book."""
        source = "файлов" if only else "архива" if is_archive(folder) else "папки"
        try:
            encoding = self.encoding.text().strip() or None
            joined = awaited(self, "Книга собирается…", lambda: join_archive(folder, encoding) if is_archive(folder) else join_folder(folder, encoding, only))
            target = target or joined_name(folder)
            if target.suffix.lower() != ".txt":
                raise ValueError("Собранная книга сохраняется с расширением .txt.")
            validate_job_paths(only or [], None, [target], force=True)
            force = target.exists() or target.is_symlink()
            # New chapters at the end change nothing of the book, and nothing is written when there are none.
            joined = joined.like(target)
            added = joined.growth(target) if force else None
            if force and added is None and not dialogs._confirm_replace(self, "Собрать книгу заново?", str(target)):
                return
            if added != "":
                write_outputs([(target, joined.write)], force=force)
        except Stopped:
            self.status.setText("Остановлено, книга не собрана.")
            return
        except (ValueError, OSError) as exc:
            self.status.setText(window_words(f"Не удалось собрать книгу из {source}. {describe(exc)}"))
            return
        self._show_options(0)
        self.source.setText(str(target))
        self.source.setFocus()
        copies = f", повторов пропущено {len(joined.copies)}" if joined.copies else ""
        if only and len(only) == 1:
            self.status.setText(f"Книга сохранена в TXT и выбрана: {target.name}")
            return
        if added is not None:
            self.status.setText(f"{'Новые главы добавлены' if added else 'Новых глав нет'}: файлов {len(joined.files)}{copies} · {target.name}")
            return
        self.status.setText(f"Книга собрана{'' if only else f' из {source}'}: файлов {len(joined.files)}{copies} · {target.name}")

    def _arguments(self, action, config, source, output, replacements):
        command = "inspect" if action == "boundaries" else "translate" if action in (*CACHED_ACTIONS, "read") else action
        args = ["-m", "ai_translator.cli", command, "--json-events", f"--config={config}"]
        if txt_map := self._map_path():
            args.append(f"--txt-map={txt_map}")
        if self.cache.text().strip():
            args.append(f"--state={self.cache.text().strip()}")
        if self.glossary.text().strip():
            args.append(f"--glossary={self.glossary.text().strip()}")
        if self.series.text().strip():
            args.append(f"--series={self.series.text().strip()}")
        if source.suffix.lower() == ".txt" and self.encoding.text().strip():
            args.append(f"--encoding={self.encoding.text().strip()}")
        selection = self.operation.currentData() if command == "inspect" else action
        if action == "boundaries":
            args.append("--sample-boundaries")
        if command == "inspect":
            # The finished part comes from the cache of the full translation, so the estimate is the translation's.
            args += ["--for", "translate" if selection in CACHED_ACTIONS else selection]
        if selection != "glossary":
            if self.leave_failed.isChecked():
                args.append("--leave-failed")
            if not self.auto_glossary.isChecked():
                args.append("--no-auto-glossary")
            if self.edit.isChecked():
                args.append("--edit")
                if self.review_edits.isChecked():
                    args.append("--repair-review" if self.repair_review.isChecked() else "--review-edits")
                if self.retry_kept_drafts.isChecked() and selection not in (*CACHED_ACTIONS, "read"):
                    args.append("--retry-kept-drafts")
        if self.ready.text().strip() and selection in (*BOOK_ACTIONS, "read"):
            args.append(f"--ready={self.ready.text().strip()}")
            if self.edit.isChecked() and self.edit_ready.isChecked():
                args.append("--edit-ready")
        if self.first.value() > 1 and selection != "sample":
            args.append(f"--from-chapter={self.first.value()}")
        if self.until.value() and selection != "sample":
            args.append(f"--until-chapter={self.until.value()}")
        if action in BOOK_ACTIONS and self.bilingual.isChecked():
            args.append("--bilingual")
        if action in BOOK_ACTIONS and self.name_list.isChecked():
            args.append("--name-list")
        if action in BOOK_ACTIONS and self.footnotes.isChecked():
            args.append("--footnotes")
        if action in (*BOOK_ACTIONS, "read"):
            args.append(f"--save-pairs={config.with_name(PAIRS_NAME)}")
        if self._cover_wanted() and action in BOOK_ACTIONS:
            if cover := self.cover.text().strip():
                args.append(f"--cover={self._beside_book(cover)}")
            args += [f"{flag}={text}" for flag, field in (("--title", self.title), ("--author", self.author)) if (text := field.text().strip())]
        if action == "read":
            # The book itself is not wanted, only the table; both go with the folder of the run.
            args += ["--partial", f"--output={config.with_name('book' + book_suffix(source))}", *(["--proofreading"] if self.proofreading.isChecked() else [])]
        elif action == "partial":
            args += ["--partial", f"--output={output}", *(f"--replace-existing={path}" for path in replacements)]
        elif action == "rename":
            args += [*(f"--rename={pair}" for pair in self._renames()),
                     f"--output={output}", *(f"--replace-existing={path}" for path in replacements)]
        elif action == "fix":
            phrase, listed = self.fix_phrase.text().strip(), self.fix_file.text().strip()
            args.append(f"--fix-file={listed}" if listed else
                        f"--unfix={phrase}" if self.fix_undo.isChecked() else f"--fix={phrase}")
            if listed or self.fix_undo.isChecked():
                pass
            elif text := self.fix_text.toPlainText().strip():
                args.append(f"--fix-text={text}")
            elif remark := self.fix_remark.text().strip():
                args.append(f"--remark={remark}")
            if self.wait_for_limit.isChecked():
                args.append("--wait-for-limit")
            if self.budget.value() >= 0:
                args += ["--max-calls", str(self.budget.value())]
            if self.max_cost.value() and self.provider_key in PAID_PROVIDERS:
                args += ["--max-cost", str(self.max_cost.value())]
            args += [f"--output={output}", *(f"--replace-existing={path}" for path in replacements)]
        elif command != "inspect":
            args.append(f"--output={output}")
            if action in ("translate", "sample") and self.proofreading.isChecked():
                args.append("--proofreading")
                if action == "translate" and self.mend.isChecked():
                    args.append("--mend")
                    if self.mend_doubts.isChecked():
                        args.append("--mend-of=meaning_changed,number_changed")
            if self.wait_for_limit.isChecked():
                args.append("--wait-for-limit")
            if self.budget.value() >= 0:
                args += ["--max-calls", str(self.budget.value())]
            if self.max_cost.value() and self.provider_key in PAID_PROVIDERS:
                args += ["--max-cost", str(self.max_cost.value())]
            mode = self.total_budget_mode.currentIndex()
            if mode:
                flag = "--tighten-total-calls" if self.limit_tighten_only else "--max-total-calls"
                args += [flag, str(self.total_budget.value() if mode == 1 else -1)]
            for path in replacements:
                args.append(f"--replace-existing={path}")
            if action != "glossary" and self.save_glossary.text().strip():
                args.append(f"--save-glossary={self.save_glossary.text().strip()}")
        if selection == "sample":
            chapter = self.chapter.currentData()
            if chapter is not None:
                chapter_file = config.with_name("chapters.json")
                chapter_file.write_text(json.dumps({
                    "version": 1,
                    "chapters": chapter if isinstance(chapter, tuple) else [chapter],
                    "revision": self.chapter_revision,
                }), encoding="utf-8")
                args.append(f"--chapter-file={chapter_file}")
            else:
                args += ["--batches", str(self.batches.value())]
                args += ["--spread"] if self.spread.isChecked() else ["--start-batch", str(self.start_batch.value())]
        if action == "sample":
            args.append("--sample-pairs")
            if self.edit.isChecked():
                args.append("--sample-versions")
        return args + ["--", str(source)]

    def start(self, action):
        if self.process is not None:
            return
        if action == "fix" and not self.fix_phrase.text().strip() and not self.fix_file.text().strip():
            self._show_options(0)
            self.fix_phrase.setFocus()
            self.status.setText("Укажите фразу из абзаца, который нужно исправить.")
            return
        if action == "rename":
            try:
                for pair in self._renames():
                    parse_rename(pair)
            except ValueError as exc:
                self._show_options(0)
                self.old_name.setFocus()
                self.status.setText(str(exc) if self.old_name.text().strip() else "Укажите имя, которое стоит в книге.")
                return
        source_text = self.source.text().strip()
        source = Path(source_text)
        if action != "doctor" and not source.is_file():
            self.status.setText("Исходный файл не найден.")
            return
        if action != "doctor":
            # A bare name means a file beside the book, as the placeholders suggest, not in the app's own folder.
            base = source.absolute().parent
            for field in (self.output, self.cache, self.glossary, self.save_glossary, self.series, self.txt_map, self.fix_file, self.ready):
                typed = field.text().strip()
                if not typed:
                    continue
                path = Path(typed).expanduser()
                if not path.is_absolute():
                    path = base / path
                if str(path) != typed:
                    # The same cache written out in full is not another cache, so its request limit choice stays.
                    blocked = field.blockSignals(field is self.cache)
                    field.setText(str(path))
                    field.blockSignals(blocked)
            if glossary := self.glossary.text().strip():
                try:
                    self.user_terms.update(expand_glossary(load_glossary(Path(glossary))))
                except (OSError, ValueError, RecursionError):
                    pass  # The run reports an unreadable glossary itself.
        sampling = action == "sample" or (action in ("inspect", "boundaries") and self.operation.currentData() == "sample")
        if sampling and self.chapter.currentData() is not None and not self._chapter_is_current(source):
            return
        if action not in ("doctor", "chapters"):
            try:
                profile = self._profile_text()
            except ValueError as exc:
                self._show_options(1)
                if isinstance(exc, ModelSettingError):
                    model, effort = self.models[STAGES.index(exc.stage)]
                    (model if exc.field == "model" else effort).setFocus()
                self.status.setText(str(exc))
                return
        try:
            state = None
            if action in OPERATIONS:
                cache = self.cache.text().strip()
                state = Path(cache) if cache else default_state_path(source)
        except (OSError, ValueError) as exc:
            self.status.setText(f"Не удалось открыть кеш. {describe(exc)}")
            return
        # An estimate reads the typed cache too, so it is checked for every action that opens one.
        typed_cache = Path(self.cache.text().strip()) if self.cache.text().strip() else None
        if typed_cache is not None and action not in ("doctor", "chapters") and not typed_cache.parent.is_dir():
            self._point(self.cache, f"Папка для файла кеша не существует: {typed_cache.parent}")
            return
        output = None
        replacements = []
        chapter = self.chapter.currentData() if action == "sample" else None
        if action in OPERATIONS:
            suggested = self._suggested_output(source, action, chapter)
            output = Path(self.output.text().strip()) if self.output.text().strip() else suggested
            formats = output_suffixes(source) if action in BOOK_ACTIONS else GLOSSARY_FILES if action == "glossary" else (book_suffix(suggested),)
            if book_suffix(output) not in formats:
                self._point(self.output, f"Для этого действия укажите выходной файл {' или '.join(map(str.upper, formats))}.")
                return
            destinations = [output]
            if action not in ("glossary", *CACHED_ACTIONS) and self.save_glossary.text().strip():
                extra_glossary = Path(self.save_glossary.text().strip())
                if extra_glossary.suffix.lower() not in GLOSSARY_FILES:
                    self._point(self.save_glossary, "Выходной глоссарий должен иметь расширение .json, .xlsx или .csv.")
                    return
                destinations.append(extra_glossary)
            reads = [source]
            if txt_map := self._map_path():
                reads.append(txt_map)
            if glossary := self.glossary.text().strip():
                reads.append(Path(glossary))
            if series := self.series.text().strip():
                reads.append(Path(series))
            if (ready := self.ready.text().strip()) and action in BOOK_ACTIONS:
                reads.append(Path(ready))
            if action == "fix" and (listed := self.fix_file.text().strip()):
                reads.append(Path(listed))
            try:
                validate_job_paths(reads, state, destinations, force=True)
                existing = [str(path) for path in destinations if path.exists() or path.is_symlink()]
            except (ValueError, OSError) as exc:
                self.status.setText(describe(exc))
                return
            if existing:
                if not dialogs._confirm_replace(self, "Заменить файлы?", "\n".join(existing)):
                    return
                replacements = existing
        if action != "doctor" and source_text != self.source.text().strip():
            return

        args = ["-m", "ai_translator.cli", "doctor", "--json-events", "--provider", self.provider_key]
        if action == "chapters":
            args = ["-m", "ai_translator.cli", "inspect", "--list-chapters", "--json-events"]
            if source.suffix.lower() == ".txt" and self.encoding.text().strip():
                args.append(f"--encoding={self.encoding.text().strip()}")
            if txt_map := self._map_path():
                args.append(f"--txt-map={txt_map}")
            args += ["--", str(source)]
        elif action != "doctor":
            try:
                self.job_config = TemporaryDirectory(prefix="ai-translator-desktop-")
                config = Path(self.job_config.name, "settings.toml")
                config.write_text(profile, encoding="utf-8")
                args = self._arguments(action, config, source, output, replacements)
            except OSError as exc:
                if self.job_config is not None:
                    self.job_config.cleanup()
                    self.job_config = None
                self.status.setText(f"Не удалось подготовить настройки запуска. {describe(exc)}")
                return

        self._store_preferences()
        self._start_log_section(action, source if action != "doctor" else None)
        if action == "inspect":
            self.budget_status.hide()
        if output is not None and action not in CACHED_ACTIONS:
            # Saving the finished part or one paragraph must not replace the translation that «Вернуть» would bring back.
            self.job_snapshot = self._remember_last_run(action, source, output, profile)
            if self.job_snapshot is None:
                self.log.appendPlainText("Не удалось сохранить параметры последнего запуска.")
        if action in OPERATIONS:
            # A new result replaces the kept sample, whichever action produces it.
            self.last_output = self.last_output_selection = None
            self.preview.set_pairs(None, [])
        self.results.setCurrentIndex(0)
        self.status.setText({"doctor": "Проверка входа…", "chapters": "Чтение оглавления…"}.get(action, "Подготовка книги…"))
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.job_started = monotonic()
        self.last_progress = None
        self.checked_provider = None
        self.elapsed_timer.start()
        self.pace = Pace()
        self.close_when_finished = False
        self.pending_output = None
        self.pending_export = None
        self.pending_sample = []
        self.pending_glossary = {}
        self.review_read_error = ""
        self.job_action = action
        self.job_book = Path(source).name
        self.job_matches_source = True
        self.job_events = {}
        self.job_fixes = {}
        self.job_versions = action == "sample" and self.edit.isChecked()
        # The model that wrote the published text: the edit's, if there is one.
        model = self.models[STAGES.index("edit" if self.edit.isChecked() else "translate")][0].currentText().strip()
        self.job_made_with = f"{PROVIDERS[self.provider_key]}, {model}"
        self.stdout = b""
        self.stderr_decoder.reset()
        self.stderr = ""
        self.inspect_files = self._plan_file_versions() if action == "inspect" else None
        self.worker_success = ""
        self.worker_error = ""
        self.worker_failure = None
        self.worker_finished = 0
        self.cancel_requested = False
        # Saving the finished part neither counts requests nor changes the limit kept in the cache.
        self.job_state = state if action != "partial" else None
        self.budget_final_received = False

        process = QProcess(self)
        self.process = process
        self.job_selection = self._result_selection(
            (source_text, action, chapter, self.chapter_revision if chapter is not None else None)
        )
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUTF8", "1")
        if os.name == "posix":
            process.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)
            process.started.connect(self._remember_worker_group)
        process.setProcessEnvironment(env)
        process.readyReadStandardOutput.connect(self._read_events)
        process.readyReadStandardError.connect(self._read_stderr)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._process_error)
        self.options.setDisabled(True)
        self._update_form()
        self.stop.setEnabled(True)
        process.start(*worker_command(args))

    def _start_log_section(self, action, source):
        """Keep earlier runs in the journal and separate them with a heading that names the run and its time."""
        label = {"doctor": "Проверка входа", "chapters": "Оглавление", "inspect": "Оценка запросов",
                 "boundaries": "Границы пробы", "read": "Чтение перевода"}.get(action, OPERATIONS.get(action, action))
        heading = f"── {label}" + (f" · {source.name}" if source is not None else "") + f" · {datetime.now():%H:%M:%S} ──"
        if self.log.document().characterCount() > 1:
            self.log.appendPlainText("")
        self.log.appendPlainText(heading)

    def _read_stderr(self, final=False):
        data = bytes(self.process.readAllStandardError()) if self.process is not None else b""
        # An incremental decoder keeps a UTF-8 character split between two reads intact.
        lines = (self.stderr + self.stderr_decoder.decode(data, final=final)).split("\n")
        self.stderr = "" if final else lines.pop()
        content = "\n".join(line.rstrip("\r") for line in lines).rstrip()
        if content:
            self.log.appendPlainText(content)

    def _read_events(self):
        data = bytes(self.process.readAllStandardOutput()) if self.process is not None else b""
        chunks = (self.stdout + data).split(b"\n")
        self.stdout = chunks.pop()
        for chunk in chunks:
            self._read_line(chunk)

    def _read_remaining_events(self):
        self._read_events()
        # The worker may exit without a newline after its last event; that event still counts.
        tail, self.stdout = self.stdout, b""
        self._read_line(tail)

    def _read_line(self, chunk: bytes) -> None:
        text = chunk.decode("utf-8", errors="replace").rstrip("\r")
        if not text.strip():
            return
        try:
            event = json.loads(chunk)
        except (ValueError, RecursionError):
            event = None
        if not isinstance(event, dict) or not isinstance(event.get("event"), str):
            # A line that is not an event of this window's protocol is shown as plain text and never stops reading.
            self.log.appendPlainText(text)
            return
        try:
            self._handle_event(event, text)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
            self.log.appendPlainText(f"Не удалось разобрать событие переводчика ({type(exc).__name__}): {text}")

    def _append_log(self, message: str, progress: bool = False) -> None:
        # The journal keeps 1000 lines, so a run's counter keeps one line and leaves room for its warnings.
        last = self.log.document().lastBlock()
        if progress and self.log_progress is not None and last.text() == self.log_progress:
            cursor = QTextCursor(last)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(message)
        else:
            self.log.appendPlainText(message)
        self.log_progress = message if progress else None

    def _handle_event(self, event: dict, text: str) -> None:
        kind = event["event"]
        message = event.get("message")
        if not isinstance(message, str):
            message = text
        if not self.job_matches_source:
            if kind == "request_budget" and event.get("changed"):
                self._clear_saved_limit(self.job_snapshot)
            if kind not in {"sample_glossary", "sample_pair", "proofreading_item", "chapters"}:
                self._append_log(message, kind == "progress")
            return
        if kind == "sample_glossary":
            glossary = event.get("glossary")
            if not isinstance(glossary, dict):
                raise TypeError("glossary")
            self.pending_glossary = glossary
            return
        if kind == "proofreading_item":
            if not self.review_read_error:
                try:
                    if self.pending_review is None:
                        self.pending_review = ProofreadingRows()
                        self.settled_doubts = self._settled_doubts()
                        self.destroyed.connect(self.pending_review.close)
                    mendable = _mendable(event)
                    self.pending_review.append(message, doubt=event.get("attention") is True, mendable=mendable,
                                               settled=mendable is not None and mendable.key in self.settled_doubts,
                                               kind=str(event.get("status", "")), shown=_shown(event, message))
                except OSError as exc:
                    self.review_read_error = f"Не удалось загрузить адреса вычитки. {describe(exc)}"
                    self.log.appendPlainText(self.review_read_error)
            return
        if kind == "chapters_left":
            # The window has a button for it.
            return
        if kind == "sample_pair":
            original, translation = event.get("original"), event.get("translation")
            if not isinstance(original, str) or not isinstance(translation, str):
                raise TypeError("sample_pair")
            self.pending_sample.append(SamplePair(original, translation, event.get("draft"),
                                                  event.get("edited"), event.get("review_choice")))
            return
        if kind == "chapters":
            entries, revision = event.get("chapters"), event.get("revision")
            if not isinstance(entries, list) or not all(
                isinstance(entry, dict) and type(entry.get("number")) is int and isinstance(entry.get("title"), str)
                and type(entry.get("units")) is int
                for entry in entries
            ) or not (revision is None or isinstance(revision, str)):
                raise TypeError("chapters")
            self._set_chapters(entries, revision)
            self._update_form()
            self.worker_success = (f"Глав с китайским текстом: {len(entries)}. Выберите главу для пробы."
                                   if entries else message)
            return
        if kind in {"inspection", "bilingual_book", "language", "repeated", "chapter_gaps", "absent", "lost_characters", "copies", "long_book", "site_lines", "sample_range", "plan", "cache_replay", "new_requests", "expected_cost", "request_budget",
                    "requests", "usage", "projection", "output", "notice", "partial", "fix", "fixes", "fixes_outdated", "renames", "mending", "proofreading", "worn_phrases", "worst_chapters", "footnotes", "kept_drafts",
                    "glossary_skipped", "names_respelled", "glossary_doubts", "gender_advice", "rename_advice", "left_untranslated", "series", "series_saved"}:
            self.job_events.setdefault(kind, event)
        if kind in ("fix", "fix_failed"):
            # A list has many paragraphs; «Итог» shows what became of each, the failed ones first.
            self.job_fixes.setdefault(kind, []).append(message)
        if kind != "output" or event.get("role") != "pairs":
            # The tab «Чтение» gets its texts from a file that the reader has no use for.
            self._append_log(message, kind == "progress")
        if kind == "progress":
            self.status.setText(message)
            current, total = event.get("current"), event.get("total")
            if type(current) is int and type(total) is int and 0 < current <= total:
                self._show_progress(current, total, message, event.get("stage"))
        elif kind in ("retry", "limit_wait"):
            # The run waits before it asks again; without this the window would look stuck.
            self.status.setText(window_words(message))
            if kind == "limit_wait":
                self._show_wait(event.get("until"))
        elif kind in ("error", "cancelled", "budget", "authentication", "usage_error"):
            self.worker_failure = event
            self.worker_error = window_words(message)
            # The batches that «Сохранить готовую часть» would put into the book.
            self.worker_finished = event["finished"] if type(event.get("finished")) is int else 0
            if kind == "budget" and (field := BUDGET_FIELDS.get(str(event.get("option")))):
                self.worker_error += f" Лимит задаётся в поле «{field}»."
            elif event.get("option") == "--wait-for-limit":
                self.worker_error += f" Чтобы перевод подождал и продолжил сам, отметьте «{self.wait_for_limit.text()}»."
            elif event.get("option") == "--leave-failed":
                self.worker_error += f" Чтобы закончить книгу без этого абзаца, отметьте «{self.leave_failed.text()}»."
        elif kind == "authentication_ok":
            self.worker_success = message
        elif kind == "chapters_taken":
            if type(event.get("chapters")) is not int or type(event.get("total")) is not int:
                raise TypeError("chapters_taken")
            self.job_events[kind] = event
        elif kind == "request_budget":
            attempts, ceiling = event.get("attempts"), event.get("ceiling")
            if type(attempts) is not int or not (ceiling is None or type(ceiling) is int):
                raise TypeError("request_budget")
            self.job_events[kind] = event
            self._show_budget(attempts, ceiling)
            if event.get("changed"):
                self.total_budget_mode.setCurrentIndex(0)
                self._clear_saved_limit(self.job_snapshot)
            if event.get("phase") == "final":
                self.budget_final_received = True
        elif kind == "output":
            path = event.get("path")
            if not isinstance(path, str):
                raise TypeError("output")
            role = event.get("role")
            if role in ("doubts", "pairs") or self.job_action == "read":
                return
            if role == "glossary" or role is None and self.pending_output is not None:
                self.pending_export = Path(path)
            else:
                self.pending_output = Path(path)

    def _show_wait(self, until) -> None:
        """The end of the wait in the title, and in the estimate of the time left."""
        try:
            end = datetime.fromisoformat(until).astimezone()
        except (TypeError, ValueError, OverflowError):
            return
        now = datetime.now().astimezone()
        self.pace.wait((end - now).total_seconds(), monotonic())
        self.setWindowTitle(f"Ждёт до {end:%H:%M} · {self.job_book}" if end.date() == now.date() else
                            f"Ждёт до {end:%d.%m %H:%M} · {self.job_book}")
        if self.last_progress is not None:
            self._refresh_progress_label()

    def _show_progress(self, current: int, total: int, message: str, stage=None) -> None:
        """Show «Перевод 3/12» on the bar with the elapsed time and a rough estimate of the rest of the stage."""
        now = monotonic()
        self.pace.step(stage, current, total, now)
        # The stages of parallel lanes share a total; the bar shows the furthest step instead of moving back.
        floor = self.progress.value() if self.progress.maximum() == total and self.progress.minimum() == 0 else -1
        self.progress.setRange(0, total)
        self.progress.setValue(max(floor, current - 1))
        self.last_progress = (current, total, message, stage)
        # The taskbar shows the title of a window that is behind the others.
        self.setWindowTitle(f"{message} · {self.job_book}")
        self._refresh_progress_label()
        self.progress.setTextVisible(True)

    def _refresh_progress_label(self) -> None:
        if self.last_progress is None or self.job_started is None:
            return
        _, total, message, stage = self.last_progress
        now = monotonic()
        label = message.replace("%", "%%")
        label += f" · {duration_text(now - self.job_started)}"
        if (remaining := self.pace.remaining(stage, total, now)) is not None:
            label += f" · осталось ≈ {duration_text(remaining)}"
        self.progress.setFormat(label)

    def _plan_file_versions(self):
        source = Path(self.source.text().strip())
        files = [source]
        for control in (self.glossary, self.series, self.txt_map, self.ready):
            if value := control.text().strip():
                files.append(Path(value))
        try:
            state = state_for_reading(Path(self.cache.text().strip()) if self.cache.text().strip()
                                      else default_state_path(source))
            # The estimate rolls back a write that a stopped run left half done, which changes the cache file.
            # Done first, the plan is not marked out of date by that change.
            if state.is_file():
                finish_interrupted_write(state.resolve())
            files.extend((state, state.with_name(state.name + "-wal")))
        except (OSError, ValueError):
            pass
        versions = []
        for path in files:
            try:
                info = path.stat()
            except (OSError, ValueError):
                versions.append((path, None))
            else:
                versions.append((path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
        return versions

    def _invalidate_plan(self):
        if self.plan_inputs is not None:
            self.plan_inputs = None
            self.plan_timer.stop()
            self.plan_summary.setPlainText(f"{PLAN_STALE}\n\n{self.plan_text}")

    def _check_plan_files(self):
        if self.plan_inputs is not None and self.plan_inputs != self._plan_file_versions():
            self._invalidate_plan()

    def _show_plan(self):
        """First what the run asks of the model, then what the limits leave of it."""
        events = self.job_events
        inspection, plan, replay = events["inspection"], events["plan"], events["cache_replay"]
        selected, action = inspection["chapters"], inspection["operation"]
        title = OPERATIONS[action]
        if len(selected) > 10:
            title += f" · выбрано глав: {len(selected)}"
        elif selected:
            title += f" · {'глава' if len(selected) == 1 else 'главы'} " + ", ".join(map(str, selected))
        elif action == "sample":
            title += f" · пакетов {inspection['selected_batches']} из {inspection['batches']}"
        else:
            title += f" · вся книга · абзацев {inspection['units']}"
        if characters := inspection.get("characters"):
            title += f" · иероглифов {characters:,}".replace(",", " ")
        stages = {stage: plan[stage] for stage in ("glossary", "translate", "edit", "review")}
        fresh = events["new_requests"]["stages"] if "new_requests" in events else {} if replay["complete"] else stages
        needed = sum(fresh.values())
        rows = [title, ""]
        if replay["complete"]:
            rows.append(replay["message"] if not replay["reusable_answers"] else
                        f"Всё уже переведено: новых запросов к модели не будет, готовых ответов в кеше {replay['reusable_answers']}.")
        else:
            parts = ", ".join(f"{STAGE_NAMES[stage]} {amount}" for stage, amount in fresh.items() if amount)
            about = "не больше" if plan["conditional_review"] else "примерно" if plan["provisional"] or "new_requests" in events else "всего"
            rows.append(f"Новых запросов к модели понадобится {about} {needed}: {parts}.")
            if ready := replay["reusable_answers"]:
                rows.append(f"Готовых ответов из прежних запусков: {ready}{'' if 'new_requests' in events else ' или больше'}. Они в кеше, и запросов на них не будет.")
        if "expected_cost" in events:
            rows.append(events["expected_cost"]["message"])
        if plan["conditional_review"]:
            rows.append("Сверка понадобится только там, где редактура что-то изменит.")
        rows.append("")
        budget = events.get("request_budget", {})
        attempts, ceiling = budget.get("attempts", 0), budget.get("ceiling")
        mode, run_limit = self.total_budget_mode.currentIndex(), self.budget.value()
        effective = ceiling
        if mode:
            pending = self.total_budget.value() if mode == 1 else None
            effective = min(ceiling, pending) if ceiling is not None and pending is not None and self.limit_tighten_only else pending
        rows.append("За один запуск разрешено новых запросов: " + (f"{run_limit}." if run_limit >= 0 else "сколько понадобится."))
        if ceiling is not None or mode:
            rows.append(f"За все запуски сделано {attempts}" + (f" из {ceiling}." if ceiling is not None else ", общего лимита нет."))
        if mode:
            rows.append("Общий лимит при запуске будет снят." if effective is None else f"Общий лимит при запуске станет {effective}.")
        limits = [limit for limit in (max(0, effective - attempts) if effective is not None else None, run_limit) if limit is not None and limit >= 0]
        if limits and needed > (available := min(limits)):
            rows.append(f"Этого хватит на часть: сейчас доступно {available}. Готовое останется в кеше, следующий запуск продолжит с этого места."
                        if available else "Новые запросы сейчас не разрешены: увеличьте лимит, чтобы продолжить.")
        if "sample_range" in events:
            rows.extend(("", events["sample_range"]["message"]))
        for kind in ("bilingual_book", "long_book", "copies", "site_lines", "repeated", "chapter_gaps", "absent", "lost_characters", "language"):
            if kind in events:
                rows.insert(1, window_words(events[kind]["message"]))
        self.plan_text = "\n".join(rows)
        self.plan_inputs = self.inspect_files
        self.plan_summary.setPlainText(self.plan_text)
        self.plan_timer.start()
        self._check_plan_files()
        self.results.setCurrentWidget(self.plan_summary)

    def _note_chapters(self, event: dict | None) -> None:
        if event is None:
            self.taken_chapters = None
            return
        taken, total = event["chapters"], event["total"]
        before = self.taken_chapters
        # The reader who took 50 chapters and then the next 50 is offered 50 more, not 100.
        step = (taken - event["first"] + 1 if "first" in event else before[2]
                if before is not None and before[0] + before[2] == taken and before[1] == total else taken)
        self.taken_chapters = taken, total, step

    def _finish_summary(self, success):
        events = self.job_events
        if self.job_action == "inspect" and success and "plan" in events:
            self._show_plan()
        elif self.job_action == "boundaries" and success:
            detail = events.get("sample_range", {}).get("message") or "В выбранной пробе нет китайского текста."
            self.run_summary.setPlainText(detail)
            self.status.setText("Границы пробы показаны во вкладке «Итог».")
            self.results.setCurrentWidget(self.run_summary)
        elif self.job_action == "read" and success:
            if "notice" in events:
                self.status.setText("В кеше нет перевода этой книги с такими параметрами. Задайте те же, что при переводе.")
            else:
                partial = events["partial"]
                self.status.setText("Книга открыта для чтения." if partial["finished"] == partial["batches"] else
                                    f"Открыта готовая часть: пакетов {partial['finished']} из {partial['batches']}.")
                if "proofreading" in events:
                    self.review_summary.set_report(events["proofreading"], self._take_pending_review())
                    self._mark_doubts()
                    self._offer_worn()
                self.results.setCurrentWidget(self.reading)
        elif self.job_action in OPERATIONS:
            rows = [OPERATIONS[self.job_action]]
            # A book with a remark about a name or a row that was not found is still a book.
            if "notice" in events and success and (self.pending_output is None or self.job_action == "glossary"):
                self.status.setText("Готовой части пока нет." if self.job_action == "partial"
                                    else "Китайский текст не найден.")
            rows.append(self.status.text())
            if "chapters_taken" in events:
                rows.append(events["chapters_taken"]["message"])
            if self.job_action in CACHED_ACTIONS:
                rows.extend(events[kind]["message"] for kind in ("partial", "notice") if kind in events)
                rows.extend(message for kind in ("fix_failed", "fix") for message in self.job_fixes.get(kind, []))
            if "glossary_skipped" in events:
                rows.append("Термины части пакетов собрать не удалось: пакеты названы во вкладке «Журнал». "
                            "Недостающие термины можно внести в глоссарий вручную.")
            if "names_respelled" in events:
                rows.append(window_words(events["names_respelled"]["message"]))
            if "glossary_doubts" in events:
                rows.append(window_words(events["glossary_doubts"]["message"]))
                self._offer_rename(events["glossary_doubts"].get("pairs"))
            rows.extend(events[kind]["message"] for kind in ("series", "series_saved", "renames") if kind in events)
            if "fixes" in events:
                rows.append(events["fixes"]["message"])
            if "fixes_outdated" in events:
                rows.append(window_words(events["fixes_outdated"]["message"]))
            if "mending" in events:
                rows.append(events["mending"]["message"])
            if "proofreading" in events and success:
                settled = self.pending_review.settled if self.pending_review is not None else 0
                rows.append(events["proofreading"]["message"] + (f" Из них вы уже отметили как верные: {settled}." if settled else ""))
            for kind in ("worst_chapters", "worn_phrases", "footnotes"):
                if kind in events:
                    rows.append(events[kind]["message"])
            if "rename_advice" in events:
                rows.append(window_words(events["rename_advice"]["message"]))
                self._offer_rename(events["rename_advice"].get("pairs"))
            if "gender_advice" in events:
                rows.append(window_words(events["gender_advice"]["message"]))
            if "left_untranslated" in events:
                rows.append(events["left_untranslated"]["message"])
                if success:
                    self.status.setText(f"{self.status.text()} Часть абзацев осталась на китайском, "
                                        "подробности во вкладке «Итог».")
            if "kept_drafts" in events:
                # The command line names its option; the window names its own checkbox instead.
                rows.append(f"Пакетов, где редактура или сверка не удалась: "
                            f"{events['kept_drafts'].get('batches')}. Для них сохранён черновой перевод. "
                            f"Чтобы запросить их снова, отметьте «{self.retry_kept_drafts.text()}».")
                if success:
                    self.status.setText(f"{self.status.text()} Редактура или сверка не удалась в части пакетов, "
                                        "подробности во вкладке «Итог».")
            rows.extend(events[kind]["message"] for kind in ("requests", "usage", "projection") if kind in events)
            if "request_budget" in events:
                budget = events["request_budget"]
                ceiling = budget["ceiling"]
                rows.append(f"Запросов к модели за все запуски: {budget['attempts']}{f' из {ceiling}' if ceiling is not None else ''}.")
            if self.pending_output is not None and success:
                rows.extend(("", f"Результат · {self.pending_output}"))
            if self.pending_export is not None and success:
                # Also when the book had no Chinese text and only the glossary was written.
                rows.extend(([] if self.pending_output is not None else [""]) + [f"Глоссарий · {self.pending_export}"])
            self.run_summary.setPlainText("\n".join(rows))
            if self.job_action == "fix" and success:
                # The next phrase is one to fix again, not to take back.
                self.fix_undo.setChecked(False)
            if (self.job_action == "fix" and success and self.fix_lists is not None
                    and Path(self.fix_file.text().strip()).parent == Path(self.fix_lists.name).resolve()):
                # The list was made for this one run. After a spent limit it stays, and the same button goes on with it.
                self.fix_file.clear()
                self.operation.setCurrentIndex(self.operation.findData("translate"))
            if self.job_action in ("translate", "sample") and success:
                self.review_summary.set_report(events.get("proofreading"), self._take_pending_review(), fixable=self.job_action == "translate")
                if self.job_action == "translate":
                    self._mark_doubts()
                    self._offer_worn()
            if self.job_action == "sample" and success and self.review_summary.items is not None and (places := len(self.review_summary.items.doubts)):
                self.status.setText(f"{self.status.text()} Стоит проверить мест: {places}, они во вкладке «Вычитка».")
            if (rows := self._take_pending_review()) is not None:
                rows.close()
            if success and self.review_read_error and "proofreading" in events:
                self.review_summary.summary.setText(self.review_read_error)
                self.results.setCurrentWidget(self.review_summary)
            elif self.job_action != "sample" and success and "proofreading" in events and self.review_summary.items is not None and self.review_summary.items.doubts:
                self.results.setCurrentWidget(self.review_summary)
            elif not success or self.job_action != "sample" or "notice" in events:
                self.results.setCurrentWidget(self.run_summary)
            self._check_plan_files()

    def _show_budget(self, attempts: int, ceiling: int | None) -> None:
        limit = f" из {ceiling}" if ceiling is not None else ""
        self.budget_status.setText(f"Запросов к модели за все запуски: {attempts}{limit}")
        self.budget_status.show()

    def _refresh_budget(self, path: Path) -> tuple[int, int | None] | None:
        self.budget_status.hide()
        try:
            path = state_for_reading(path)
            if not path.is_file():
                return None
            with open_state_readonly(path, timeout=0.2) as db:
                budget = read_request_budget(db)
        except (sqlite3.Error, OSError) as exc:
            self.log.appendPlainText(f"Не удалось прочитать общий лимит. {describe(exc)}")
            return None
        if budget is None:
            return None
        self._show_budget(*budget)
        return budget

    def cancel(self):
        process = self.process
        if process is None or self.cancel_requested:
            return
        self.cancel_requested = True
        self.stop.setDisabled(True)
        if self.job_matches_source:
            self.status.setText("Остановка…")
        taskkill = None
        if os.name == "nt" and process.processId():
            program, *arguments = taskkill_command(process.processId())
            taskkill = QProcess(process)
            taskkill.start(program, arguments)

        def interrupt(sig):
            if process is not self.process or process.state() == QProcess.ProcessState.NotRunning:
                return
            if self.worker_group is not None:
                self._signal_process_group(self.worker_group, sig)
            elif sig == signal.SIGINT:
                process.terminate()
            else:
                process.kill()

        if taskkill is None:
            interrupt(signal.SIGINT)
        else:
            taskkill.errorOccurred.connect(lambda _: interrupt(signal.SIGINT))
            taskkill.finished.connect(lambda code, _: interrupt(signal.SIGINT) if code else None)
        timer = QTimer(process)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: interrupt(signal.SIGKILL if os.name == "posix" else signal.SIGTERM))
        timer.start(3500)

    def abandon_worker(self) -> None:
        """End a worker that is still running when the app quits, with its provider processes."""
        process = self.process
        if process is None or process.state() == QProcess.ProcessState.NotRunning:
            return
        if self.worker_group is not None:
            self._signal_process_group(self.worker_group, signal.SIGKILL)
        else:
            process.kill()
        process.waitForFinished(2000)

    def _remember_worker_group(self) -> None:
        self.worker_group = self.process.processId() or None
        if self.worker_group is not None and self.cancel_requested:
            self._signal_process_group(self.worker_group, signal.SIGINT)

    @staticmethod
    def _signal_process_group(group: int, sig: int) -> None:
        try:
            os.killpg(group, sig)
        # macOS refuses a group whose last process has ended and is not collected yet.
        except (ProcessLookupError, PermissionError):
            pass

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.worker_error = f"Не удалось запустить переводчик. {self.process.errorString()}"
            self._finished(1, QProcess.ExitStatus.CrashExit)

    def _finished(self, code, exit_status):
        self._read_remaining_events()
        self._read_stderr(final=True)
        if self.worker_group is not None:
            # The worker has exited, but the rest of its session may still be running.
            self._signal_process_group(self.worker_group, signal.SIGKILL)
            self.worker_group = None
        self.process.deleteLater()
        self.process = None
        if self.job_matches_source and self.job_state is not None and (
            self.cancel_requested or exit_status == QProcess.ExitStatus.CrashExit or not self.budget_final_received
        ):
            budget = self._refresh_budget(self.job_state)
            ceiling = budget[1] if budget is not None else None
            if budget is not None and "request_budget" in self.job_events and not self.budget_final_received:
                # The worker stopped before its final count, so the summary shows what the cache holds now.
                self.job_events["request_budget"] = {**self.job_events["request_budget"],
                                                     "attempts": budget[0], "ceiling": budget[1]}
            mode, requested = self.total_budget_mode.currentIndex(), self.total_budget.value()
            # Without a "changed" event the new limit may never have been written. It counts as applied only
            # when the cache already holds it, or a stricter one when the limit could only be tightened.
            if (mode == 0 or mode == 2 and ceiling is None
                    or mode == 1 and ceiling is not None
                    and (ceiling == requested or self.limit_tighten_only and ceiling <= requested)):
                self.total_budget_mode.setCurrentIndex(0)
                self._clear_saved_limit(self.job_snapshot)
            elif mode == 1:
                # Raising a limit needs the plain setting; anything else may only tighten what the cache holds now.
                self._use_stricter_limit(ceiling is None or ceiling > requested)
        self.job_state = None
        self.job_snapshot = None
        success = code == 0 and exit_status == QProcess.ExitStatus.NormalExit
        if self.job_config is not None:
            if self.job_matches_source:
                # Also after a run where some of the fixes failed: the table is there when the book was written.
                self._show_book(Path(self.job_config.name, PAIRS_NAME))
            self.job_config.cleanup()
            self.job_config = None
        self.options.setEnabled(True)
        self.stop.setDisabled(True)
        if success and self.job_action in {"translate", "sample"}:
            # A retry is asked for one run at a time; the next run reuses whatever this one stored. After a
            # failed or stopped run the drafts were not retried yet, so the choice stays.
            self.retry_kept_drafts.setChecked(False)
        self._update_form()
        self.progress.setRange(0, 1)
        self.progress.setTextVisible(False)
        self.job_started = None
        self.last_progress = None
        self.elapsed_timer.stop()
        # A sign-in check is not a book that was finished, so its bar stays empty.
        self.progress.setValue(int(success and self.job_matches_source and self.job_action != "doctor"))
        if success and self.job_action == "doctor":
            self.checked_provider = self.provider_key
        if not self.job_matches_source:
            if self.status.text() == PREVIOUS_BOOK_RUNNING:
                self.status.setText("Выберите действие для текущей книги.")
        elif success:
            self.status.setText(self.worker_success or "Готово.")
            self._collect_glossary()
            if self.pending_output:
                self.last_output = self.pending_output
                self.last_output_selection = self.job_selection
                if self.job_action == "translate":
                    self._note_chapters(self.job_events.get("chapters_taken"))
                self._update_form()
                if self.job_selection[1] == "sample" and self.job_selection == self._result_selection(self.output_selection):
                    self.preview.set_pairs(self.last_output, self.pending_sample, self.pending_glossary,
                                           versions_enabled=self.job_versions, made_with=self.job_made_with)
                    self.results.setCurrentWidget(self.preview)
        elif self.cancel_requested:
            self.status.setText("Остановлено. Повторный запуск использует готовые пакеты из кеша."
                                if self.job_action in OPERATIONS and self.job_action not in CACHED_ACTIONS else "Остановлено.")
        else:
            if self.worker_error:
                self.status.setText(self.worker_error)
            elif exit_status == QProcess.ExitStatus.CrashExit:
                # On a crash the number is the signal that ended the worker, not an exit code.
                self.status.setText(f"Переводчик аварийно завершился (сигнал {code}). См. журнал."
                                    if os.name == "posix" and code > 0 else
                                    "Переводчик аварийно завершился. См. журнал.")
            else:
                self.status.setText(f"Переводчик завершился с кодом {code}. См. журнал.")
        # A worker that was killed says nothing, but once the second batch has begun, the first one is ready.
        if not success and self.job_matches_source and self.job_action == "translate" and (self.worker_finished or any(
                stage == "Перевод" and reached[0] > 1 for (stage, _), reached in self.pace.stages.items())):
            self.status.setText(f"{self.status.text()} Переведённое можно прочитать: "
                                f"выберите действие «{OPERATIONS['partial']}».")
        if self.job_matches_source:
            try:
                self._finish_summary(success)
            except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
                self.log.appendPlainText(f"Не удалось показать итог запуска: события переводчика неполные ({exc!r}).")
        self._continue_queue(success)
        if self.close_when_finished:
            self.close_when_finished = False
            self.close()
        elif self.isActiveWindow() or self.job_action not in OPERATIONS:
            self.setWindowTitle(TITLE)
        else:
            # The reader is in another program: the title and the blinking icon call them back.
            self.setWindowTitle(f"{'Готово' if success else 'Остановлено' if self.cancel_requested else 'Не завершено'} · {self.job_book}")
            QApplication.alert(self)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.ActivationChange and self.process is None and self.isActiveWindow():
            self.setWindowTitle(TITLE)
        super().changeEvent(event)

    def _translate_following(self) -> None:
        """Go on with a long book: as many chapters again, and the ready ones come from the cache."""
        if self.taken_chapters is None:
            return
        taken, total, step = self.taken_chapters
        if self.first.value() > 1:
            # Whoever began in the middle reads on from there: each part is a file of its own.
            self.first.setValue(taken + 1)
        self.until.setValue(taken + step if taken + step < total else 0)
        self.start("translate")

    def _open_result(self):
        if (self.open_result.isEnabled() and self.last_output
                and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_output)))):
            self.status.setText(f"Откройте файл вручную · {self.last_output}")

    def closeEvent(self, event):
        if self.process is not None and self.cancel_requested:
            # The work is already stopping: the window closes once it has stopped, with nothing more to ask.
            event.ignore()
            self.close_when_finished = True
            if self.job_matches_source:
                self.status.setText("Остановка… Окно закроется, когда работа остановится.")
            return
        if self.process is not None:
            # A pending «yes» from an earlier question must not close the window while this one is still open.
            self.close_when_finished = False
            if not confirm(self, "Остановить работу и выйти?", "Готовые пакеты останутся в кеше.",
                           "Остановить и выйти", "Продолжить работу"):
                event.ignore()
                return
            if self.process is not None:
                event.ignore()
                self.close_when_finished = True
                self.cancel()
                return
            # The worker finished on its own while the question was open: close now, as the reader asked.
        self._store_preferences()
        self._store_layout()
        if self.queue:
            self.preferences.setValue("queue", json.dumps(list(map(str, self.queue)), ensure_ascii=False))
        self._leave_edits()
        self.preferences.setValue("readingEdits", json.dumps(self.left_edits, ensure_ascii=False))
        places = dict(list(self.left_places.items())[-READING_PLACES:])
        self.preferences.setValue("readingPlaces", json.dumps(places, ensure_ascii=False))
        self.review_summary.set_report(None, None)
        event.accept()


def _shown(event: dict, message: str) -> ReportRow | None:
    """What the table of the proofreading shows of a row of the report; None for a report without the parts."""
    if not isinstance(event.get("reason"), str) or not isinstance(event.get("original_excerpt"), str):
        return None
    address = "/".join(str(event.get(part, "")) for part in ("section", "block", "part"))
    stage = STAGE_NAMES.get(str(event.get("stage", "")), "")
    chapter = event.get("chapter_translation") or event.get("chapter_title") or ""
    return ReportRow(message, "\n".join(filter(None, (str(chapter)[:60], " · ".join(filter(None, (stage, address)))))),
                     " ".join(event["reason"].split()), str(event.get("translation_excerpt", "")), event["original_excerpt"])


def _mendable(event: dict) -> "Doubt | None":
    """What the list of places to mend shows of a row of the report."""
    def text(*names: str) -> str:
        return next((value for name in names if isinstance(value := event.get(name), str) and value), "")

    remark, original = text("remark"), text("original_excerpt")
    if not remark or not original:
        return None
    return Doubt(text("chapter_translation", "chapter_title"), text("reason"), text("translation_excerpt"), original, remark,
                 event.get("sure") is True)


def worker_command(args: list[str]) -> tuple[str, list[str]]:
    """Program and arguments that run the CLI worker, also from a frozen build where sys.executable is the app."""
    if getattr(sys, "frozen", False) and args[:2] == ["-m", "ai_translator.cli"]:
        return sys.executable, [WORKER_FLAG, *args[2:]]
    # -m would put the app's working folder first on the import path, where a queue.py or json.py would shadow
    # the standard library; -P leaves it out and keeps PYTHONPATH.
    return sys.executable, ["-P", *args] if args[:1] == ["-m"] else args


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == [WORKER_FLAG]:
        from .cli import main as cli_main
        return cli_main(arguments[1:])
    if arguments[:1] == [SUPERVISOR_FLAG]:
        # The worker of a packaged app starts each provider supervisor through the app itself.
        from .cli import main as cli_main
        return cli_main(arguments)
    configure_output()
    with russian_argparse():
        parser = argparse.ArgumentParser(
            prog="ai-translator-desktop", description="Десктопное приложение для литературного перевода книг.",
        )
        parser.add_argument("book", nargs="?", metavar="КНИГА", help="Открыть книгу или папку с главами.")
        args = parser.parse_args(argv)
    if QApplication is None:
        print(QT_ERROR, file=sys.stderr)
        return 1
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Литературный перевод")
    app.setDesktopFileName("ai-translator-desktop")
    install_qt_translations(app)
    # Ctrl+C in the terminal that started the app closes it instead of being swallowed by the Qt event loop.
    window = Window()

    def interrupt(signum, frame):
        # Ctrl+C in the terminal that started the app stops the worker the way the Stop button does, then closes;
        # the worker runs in its own session, so the terminal's signal never reaches it. A second Ctrl+C ends it.
        if window.process is None:
            app.quit()
        elif window.cancel_requested:
            window.abandon_worker()
            app.quit()
        else:
            window.close_when_finished = True
            window.cancel()

    signal.signal(signal.SIGINT, interrupt)
    # Python runs signal handlers only between bytecodes; a short timer lets it in while Qt waits for events.
    heartbeat = QTimer()
    heartbeat.timeout.connect(lambda: None)
    heartbeat.start(200)
    app.aboutToQuit.connect(window.abandon_worker)
    if args.book is not None:
        window.open_named(args.book)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
