"""Native desktop frontend for the shared CLI translation pipeline."""

import argparse
import json
import os
import signal
import sqlite3
import sys
from datetime import datetime
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import MAX_PARALLEL, STAGES, ModelSettingError, Settings, load_config, parse_config
from .console import configure_output
from .formats import chapter_revision, read_txt_document, txt_auto_title
from .paths import default_output
from .pipeline import (
    SamplePair, default_state_path, open_state_readonly, read_request_budget,
    state_for_reading,
)
from .publication import validate_job_paths, write_outputs
from .windows_job import taskkill_command

try:
    from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QTimer, Qt, QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QInputDialog,
        QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
        QPushButton, QScrollArea, QSpinBox, QSplitter, QTabWidget, QVBoxLayout, QWidget,
    )
    from . import desktop_dialogs as dialogs
    from .desktop_dialogs import GlossaryDialog, SamplePreview
    from .desktop_dialogs import _confirm_replace as _confirm_replace  # re-exported for callers and tests
    from .desktop_panels import ChapterListModel, ChapterPicker, ProofreadingRows, ProofreadingView, TxtMapEditor, chapter_matches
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
    QT_ERROR = f"Не удалось загрузить системные библиотеки Qt. {exc}"
    if "libEGL.so.1" in str(exc) and sys.platform.startswith("linux"):
        QT_ERROR += "\nНа Ubuntu 24.04 установите пакет libegl1: sudo apt install libegl1."

HISTORY_LIMIT = 20
PLAN_EMPTY = "Нажмите «Оценить запросы»."
PLAN_STALE = "Оценка устарела. Нажмите «Оценить запросы» снова."
PREVIOUS_BOOK_RUNNING = "Завершается запуск для предыдущей книги."

OPERATIONS = {"translate": "Перевести", "sample": "Перевести пробу", "glossary": "Собрать глоссарий"}
PROVIDERS = {
    "codex": "ChatGPT через Codex",
    "claude-code": "Claude Code",
    "openai-api": "OpenAI API",
    "antigravity": "Google через Antigravity",
    "anthropic-api": "Claude API",
}
FORMATS = "Книги (*.txt *.epub *.fb2)"
STAGE_LABELS = ("Глоссарий", "Перевод", "Редактура", "Сверка")
EXTRA_MODELS = {
    "codex": ("gpt-6.2-astra", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-luna"),
    "claude-code": ("opus",),
    "openai-api": ("gpt-6.2-astra", "gpt-6.1-sol"),
    "antigravity": ("gemini-4-argon",),
    "anthropic-api": ("claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5"),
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
    for stage, (model, effort) in zip(STAGES, values["models"]):
        rows.extend(("", f"[{stage}]", f"model = {json.dumps(model, ensure_ascii=False)}",
                     f"reasoning = {json.dumps(effort, ensure_ascii=False)}"))
    content = "\n".join(rows).replace("\x7f", "\\u007f") + "\n"
    parse_config(content)
    return content


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Литературный перевод")
        self.resize(1120, 710)
        self.setMinimumSize(730, 590)
        self.setAcceptDrops(True)
        self.preferences = QSettings("AI Translator", "Desktop")
        self.process = None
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
        self.pending_output = None
        self.pending_export = None
        self.pending_sample = []
        self.pending_review = None
        self.output_paths = {}
        self.glossary_paths = {}
        self.output_selection = None
        self.worker_success = ""
        self.worker_error = ""
        self.stdout = b""
        self.plan_inputs = None
        self.plan_text = ""
        self.chapter_entries = ()
        self.matching_chapters = 0
        self.job_action = None
        self.job_matches_source = False
        self.job_events = {}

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
        form = QFormLayout(setup)
        form.setContentsMargins(14, 16, 14, 14)
        form.setSpacing(10)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)

        self.source = self._path_field(form, "Исходная книга", FORMATS)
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
        for key, label in OPERATIONS.items():
            self.operation.addItem(label, key)
        form.addRow("Действие", self.operation)
        self.output = self._path_field(form, "Сохранить в", "", save=True)
        self.glossary = self._path_field(form, "Готовый глоссарий", "JSON (*.json)")
        self.edit_glossary = QPushButton("Редактировать глоссарий…")
        self.edit_glossary.clicked.connect(lambda: self._edit_glossary())
        form.addRow(self.edit_glossary)
        self.save_glossary = self._path_field(form, "Сохранить глоссарий", "JSON (*.json)", save=True)
        self.provider = QComboBox()
        for key, label in PROVIDERS.items():
            self.provider.addItem(label, key)
        form.addRow("Провайдер", self.provider)
        self.provider_hint = QLabel()
        self.provider_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.provider_hint.setWordWrap(True)
        form.addRow(self.provider_hint)
        self.auto_glossary = QCheckBox("Собирать термины автоматически")
        self.auto_glossary.setChecked(True)
        form.addRow(self.auto_glossary)
        self.edit = QCheckBox("Включить литературную редактуру")
        form.addRow(self.edit)
        self.review_edits = QCheckBox("Сверять редактуру с оригиналом")
        self.edit.toggled.connect(self._update_form)
        self.review_edits.toggled.connect(self._update_form)
        form.addRow(self.review_edits)
        self.repair_review = QCheckBox("Исправлять общие ошибки при сверке")
        self.repair_review.setToolTip("Проверяет каждый пакет и может предложить исправленный текст. "
                                      "Без кеша обычно нужен запрос на пакет. При ошибке возможен повтор.")
        self.repair_review.toggled.connect(self._update_form)
        form.addRow(self.repair_review)
        self.proofreading = QCheckBox("Показать адресную сводку вычитки")
        form.addRow(self.proofreading)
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
        chapter_row = QHBoxLayout()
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
        self.chapter_boundaries.clicked.connect(lambda: self.start("boundaries"))
        chapter_actions = QHBoxLayout()
        chapter_actions.addWidget(self.chapter_multiple)
        chapter_actions.addWidget(self.chapter_boundaries)
        form.addRow(chapter_actions)
        self.batches = self._spin(form, "Пакетов в пробе", 1, 1000, 1)
        self.start_batch = self._spin(form, "Первый пакет пробы", 1, 100000, 1)
        self.budget = self._spin(form, "Лимит запросов на запуск", -1, 100000, 20)
        self.budget.setSpecialValueText("Без лимита")
        self.budget.setToolTip("0 позволяет использовать только кеш. Лимит учитывает исправления.")
        self.cache = self._path_field(form, "Файл кеша", "База SQLite (*.sqlite3 *.sqlite *.db);;Все файлы (*)")
        self.cache.setPlaceholderText("Рядом с исходником")
        self.cache.setToolTip("Выберите существующий кеш или введите путь к новому файлу.")
        self.total_budget_mode = QComboBox()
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
        self.encoding = QLineEdit()
        self.encoding.setPlaceholderText("Автоопределение")
        form.addRow("Кодировка TXT", self.encoding)
        self.txt_map = self._path_field(form, "Карта TXT", "JSON (*.json)")
        self.txt_map.setPlaceholderText("Автоматическое оглавление")
        self.txt_map_editor = QPushButton("Редактировать карту TXT…")
        self.txt_map_editor.clicked.connect(self._edit_txt_map)
        form.addRow(self.txt_map_editor)

        model_page = QWidget()
        self._add_form_tab(model_page, "Модели и стиль")
        model_form = QFormLayout(model_page)
        model_form.setContentsMargins(14, 16, 14, 14)
        model_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        stage_grid = QGridLayout()
        stage_grid.setColumnStretch(0, 3)
        stage_grid.setColumnStretch(1, 2)
        stage_grid.addWidget(QLabel("Модель"), 0, 0)
        stage_grid.addWidget(QLabel("Reasoning"), 0, 1)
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
            effort.setAccessibleName(f"{stage} — reasoning")
            model.setToolTip("Выберите модель или введите идентификатор, доступный вашему аккаунту.")
            effort.setToolTip("Доступные уровни зависят от модели. «Авто» оставляет выбор провайдеру.")
            stage_grid.addWidget(QLabel(stage), row * 2 + 1, 0, 1, 2)
            stage_grid.addWidget(model, row * 2 + 2, 0)
            stage_grid.addWidget(effort, row * 2 + 2, 1)
            self.models.append((model, effort))
        model_form.addRow(stage_grid)
        self.reset_models = QPushButton("Модели и reasoning по умолчанию")
        self.reset_models.clicked.connect(self._reset_models)
        model_form.addRow(self.reset_models)
        self.fandom = QLineEdit()
        self.fandom.setMaxLength(2**31 - 1)
        self.style_edit = QPlainTextEdit()
        self.imported_style = None
        self.style_edit.textChanged.connect(lambda: setattr(self, "imported_style", None))
        self.style_edit.setPlaceholderText("Например, живой диалог и сдержанный тон")
        self.style_edit.setMaximumHeight(105)
        model_form.addRow("Фэндом", self.fandom)
        model_form.addRow("Стиль", self.style_edit)
        self.batch_size = self._spin(model_form, "Символов в пакете", 400, 12000, 2400)
        self.parallel = self._spin(model_form, "Глав одновременно", 1, MAX_PARALLEL, 1)
        self.parallel.setToolTip(
            "Больше 1 — главы переводятся параллельно. Каждая глава начинается с китайского контекста "
            "вместо русского перевода предыдущей, поэтому прежний кеш используется только для первой главы."
        )
        self.timeout = QLineEdit()
        self.timeout.setAccessibleName("Тайм-аут запроса, с")
        self.timeout.setInputMethodHints(Qt.InputMethodHint.ImhDigitsOnly)
        model_form.addRow("Тайм-аут запроса, с", self.timeout)
        profile_actions = QHBoxLayout()
        self.load_profile = QPushButton("Загрузить TOML…")
        self.save_profile = QPushButton("Сохранить TOML…")
        self.load_profile.clicked.connect(self._choose_profile)
        self.save_profile.clicked.connect(self._export_profile)
        profile_actions.addWidget(self.load_profile)
        profile_actions.addWidget(self.save_profile)
        model_form.addRow(profile_actions)

        self.results = QTabWidget()
        splitter.addWidget(self.results)
        splitter.setSizes([490, 570])
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setAccessibleName("Журнал перевода")
        self.log.setMaximumBlockCount(1000)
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
        self.results.addTab(self.review_summary, "Вычитка")

        self.status = QLabel("Выберите книгу TXT, EPUB или FB2.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self.budget_status = QLabel()
        self.budget_status.setTextFormat(Qt.TextFormat.PlainText)
        self.budget_status.hide()
        self.source.textChanged.connect(self.budget_status.hide)
        self.cache.textChanged.connect(self.budget_status.hide)
        outer.addWidget(self.budget_status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        outer.addWidget(self.progress)
        buttons = QHBoxLayout()
        self.inspect = QPushButton("Оценить запросы")
        self.run = QPushButton("Перевести")
        self.run.setDefault(True)
        self.stop = QPushButton("Остановить")
        self.stop.setDisabled(True)
        self.open_result = QPushButton("Открыть результат")
        self.open_result.setDisabled(True)
        self.check_login = QPushButton("Проверить вход")
        buttons.addWidget(self.check_login)
        buttons.addWidget(self.inspect)
        buttons.addWidget(self.run)
        buttons.addWidget(self.stop)
        buttons.addStretch()
        buttons.addWidget(self.open_result)
        outer.addLayout(buttons)

        self.setCentralWidget(workspace)
        self.edit.setChecked(self.preferences.value("edit", False, type=bool))
        self.review_edits.setChecked(self.preferences.value("reviewEdits", False, type=bool))
        self.repair_review.setChecked(self.preferences.value("repairReview", False, type=bool))
        self.auto_glossary.setChecked(self.preferences.value("autoGlossary", True, type=bool))
        self.fandom.setText(self.preferences.value("fandom", ""))
        self._set_style(self.preferences.value("style", ""))
        self.budget.setValue(self.preferences.value("budget", 20, type=int))
        self.batch_size.setValue(self.preferences.value("batchSize", 2400, type=int))
        self.parallel.setValue(self.preferences.value("parallel", 1, type=int))
        self.timeout.setText(self.preferences.value("timeout", "300", type=str))
        self.provider.setCurrentIndex(max(0, self.provider.findData(self.preferences.value("provider", "codex"))))
        self._provider_changed()
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self.source.textChanged.connect(self._update_form)
        self.operation.currentIndexChanged.connect(self._update_form)
        self.chapter.currentIndexChanged.connect(self._update_form)
        self.start_batch.valueChanged.connect(self._update_form)
        self.batches.valueChanged.connect(self._update_form)
        self.batch_size.valueChanged.connect(self._update_form)
        self.encoding.textChanged.connect(self._update_form)
        self.txt_map.textChanged.connect(self._update_form)
        for signal_ in (
            self.source.textChanged, self.operation.currentIndexChanged, self.chapter.currentIndexChanged,
            self.encoding.textChanged, self.txt_map.textChanged, self.batches.valueChanged, self.start_batch.valueChanged,
            self.provider.currentIndexChanged, self.fandom.textChanged, self.style_edit.textChanged,
            self.batch_size.valueChanged, self.parallel.valueChanged, self.timeout.textChanged, self.cache.textChanged,
            self.glossary.textChanged,
            self.auto_glossary.toggled, self.edit.toggled, self.review_edits.toggled, self.repair_review.toggled,
            self.budget.valueChanged, self.total_budget_mode.currentIndexChanged, self.total_budget.valueChanged,
            *(editor.currentTextChanged for models in self.models for editor in models),
        ):
            signal_.connect(self._invalidate_plan)
        self.plan_timer = QTimer(self, interval=1000)
        self.plan_timer.timeout.connect(self._check_plan_files)
        self.run.clicked.connect(lambda: self.start(self.operation.currentData()))
        self.inspect.clicked.connect(lambda: self.start("inspect"))
        self.stop.clicked.connect(self.cancel)
        self.open_result.clicked.connect(self._open_result)
        self.check_login.clicked.connect(lambda: self.start("doctor"))
        self._update_last_run()
        self._update_form()

    def _add_form_tab(self, page, label):
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        self.options.addTab(scroll, label)

    def _path_field(self, form, label, filters, *, save=False):
        field = QLineEdit()
        field.setClearButtonEnabled(True)
        field.setAccessibleName(label)
        button = QPushButton("Обзор…")

        def browse():
            initial = field.text() or field.placeholderText()
            selection = filters
            suffix = ".json" if filters else Path(field.placeholderText()).suffix
            if save and not selection:
                selection = f"{suffix[1:].upper()} (*{suffix})" if suffix else FORMATS
            dialog = QFileDialog.getSaveFileName if save else QFileDialog.getOpenFileName
            filename, _ = dialog(self, label, initial, selection)
            if filename:
                if save and suffix and not Path(filename).suffix:
                    filename += suffix
                field.setText(filename)

        button.clicked.connect(browse)
        row = QHBoxLayout()
        row.addWidget(field, 1)
        row.addWidget(button)
        form.addRow(label, row)
        return field

    @staticmethod
    def _spin(form, label, minimum, maximum, value):
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        form.addRow(label, spin)
        return spin

    def _provider_changed(self):
        if self.provider_key is not None:
            self._store_models()
        self.provider_key = self.provider.currentData()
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
            protected.append(Path(txt_map))
        if self.last_output is not None:
            protected.append(self.last_output)
        if cache:
            state = Path(cache)
        elif source is not None and source.suffix.lower() in {".txt", ".epub", ".fb2"}:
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
            choice, accepted = QInputDialog.getItem(self, "Глоссарий пробы", "Термин в оригинале",
                                                    list(choices), editable=False)
            if not accepted:
                return
            term, spelling = choices[choice]
        self._edit_glossary((term, spelling, self.preview.glossary[term], pair))

    def _edit_glossary(self, context=None):
        context = context or None
        current = self.glossary.text().strip()
        try:
            dialog = GlossaryDialog(Path(current) if current else None, self, protected=self._protected_inputs(), context=context)
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось открыть глоссарий. {exc}")
            return
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.saved_path is not None:
                self.glossary.setText(str(dialog.saved_path))
                self._invalidate_plan()
                self.status.setText(f"Глоссарий сохранён · {dialog.saved_path.name}")
        finally:
            dialog.deleteLater()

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
            ("fandom", self.fandom.text()), ("style", self._style_text()),
            ("budget", self.budget.value()), ("batchSize", self.batch_size.value()),
            ("parallel", self.parallel.value()),
            ("timeout", self.timeout.text()),
        ):
            self.preferences.setValue(key, value)

    def _run_controls(self):
        return {
            "glossary": self.glossary, "save_glossary": self.save_glossary, "encoding": self.encoding,
            "auto_glossary": self.auto_glossary, "edit": self.edit, "review_edits": self.review_edits,
            "repair_review": self.repair_review, "proofreading": self.proofreading, "txt_map": self.txt_map,
            "batches": self.batches, "start_batch": self.start_batch, "budget": self.budget, "state": self.cache,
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
            when = record.get("time", "время неизвестно")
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
        layout = QVBoxLayout(dialog)
        layout.addWidget(entries)
        layout.addWidget(restore)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and entries.currentRow() >= 0:
                self._restore_last_run(json.dumps(history[entries.currentRow()], ensure_ascii=False))
        finally:
            dialog.deleteLater()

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
                record[key] = str(Path(value).absolute()) if value and control is not self.encoding else value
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

    def _forget_last_run(self):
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
            defaults = {"state": "", "repair_review": False, "txt_map": "", "proofreading": False}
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
            self.status.setText(f"Не удалось восстановить запуск. {exc}")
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
        ceiling = self._refresh_budget(state)
        if pending_limit is not None:
            if pending_limit < 0 or (ceiling is not None and ceiling <= pending_limit):
                self._clear_saved_limit(snapshot)
            else:
                self.total_budget.setValue(pending_limit)
                self.total_budget_mode.setCurrentIndex(1)
                self._use_stricter_limit(True)
        if chapter is None or self._chapter_is_current(Path(source)):
            self.status.setText(f"Параметры восстановлены · {Path(source).name}")

    def _set_style(self, text: str) -> None:
        self.style_edit.setPlainText(text)
        self.imported_style = text

    def _style_text(self) -> str:
        if self.imported_style is not None:
            return self.imported_style
        return self.style_edit.document().toRawText().replace("\u2029", "\n")

    def _profile_text(self) -> str:
        try:
            timeout = int(self.timeout.text())
        except ValueError:
            raise ValueError("Тайм-аут запроса должен быть положительным целым числом секунд.") from None
        return config_text(self.provider_key, {
            "models": list(self._model_values()),
            "fandom": self.fandom.text(), "style": self._style_text(),
            "batch_chars": self.batch_size.value(), "timeout": timeout, "parallel": self.parallel.value(),
        })

    def _load_profile(self, path: Path) -> None:
        settings = load_config(path, None)
        self._apply_profile(settings)
        self._store_preferences()

    def _apply_profile(self, settings: Settings) -> None:
        self.provider.setCurrentIndex(self.provider.findData(settings.provider))
        self._set_models(settings)
        self.fandom.setText(settings.fandom)
        self._set_style(settings.style)
        self.batch_size.setValue(settings.batch_chars)
        self.parallel.setValue(settings.parallel)
        self.timeout.setText(str(settings.timeout))

    def _choose_profile(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Загрузить настройки", "", "TOML (*.toml)")
        if not filename:
            return
        try:
            self._load_profile(Path(filename))
        except (ValueError, OSError) as exc:
            self.status.setText(f"Не удалось загрузить настройки. {exc}")
            return
        self.status.setText(f"Профиль загружен · {Path(filename).name}")

    def _export_profile(self):
        filename, _ = QFileDialog.getSaveFileName(
            self, "Сохранить настройки", "translation.toml", "TOML (*.toml)",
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
            self.status.setText(f"Не удалось сохранить настройки. {exc}")
            return
        self.status.setText(f"Профиль сохранён · {path.name}")

    def _map_path(self):
        value = self.txt_map.text().strip()
        return Path(value) if value and Path(self.source.text().strip()).suffix.lower() == ".txt" else None

    def _edit_txt_map(self):
        source = Path(self.source.text().strip())
        encoding = self.encoding.text().strip() or None
        old_map = self._map_path()
        try:
            revision = chapter_revision(source, encoding, old_map)
            document = read_txt_document(source, encoding)
            anchors = (document.load_map(old_map) if old_map is not None else
                       {line: title for line, text in enumerate(document.lines, 1) if (title := txt_auto_title(text))})
            dialog = TxtMapEditor(document, anchors, self)
            try:
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                filename, _ = QFileDialog.getSaveFileName(
                    self, "Сохранить карту", str(old_map or source.with_suffix(".chapters.json")), "JSON (*.json)",
                    options=QFileDialog.Option.DontConfirmOverwrite)
                if not filename:
                    return
                path = Path(filename)
                if not path.suffix:
                    path = path.with_suffix(".json")
                if path.suffix.lower() != ".json":
                    raise ValueError("Для карты TXT укажите путь с расширением .json.")
                protected = self._protected_inputs()
                if old_map is not None and path.absolute() == old_map.absolute():
                    protected.remove(old_map)
                for control in (self.glossary, self.save_glossary, self.output):
                    if value := control.text().strip():
                        protected.append(Path(value))
                validate_job_paths(protected, None, [path], force=True)
                force = path.exists() or path.is_symlink()
                if force and not dialogs._confirm_replace(self, "Заменить карту?", str(path)):
                    return
                if revision != chapter_revision(source, encoding, old_map):
                    raise ValueError("Книга или карта изменилась. Откройте редактор заново.")
                content = document.map_content(dialog.anchors)
                write_outputs([(path, lambda target: target.write_text(content, encoding="utf-8"))], force)
            finally:
                dialog.deleteLater()
        except (ValueError, OSError, LookupError) as exc:
            self.status.setText(f"Не удалось подготовить карту TXT. {exc}")
            return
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
            self.status.setText(f"Не удалось проверить выбранную главу. {exc}")
            return False
        self.status.setText("Выбор главы устарел. Загрузите оглавление заново и выберите главу.")
        return False

    def _result_selection(self, selection):
        source, operation, chapter, _ = selection
        if operation == "sample":
            if Path(source).suffix.lower() == ".txt":
                selection += (self.encoding.text().strip(),)
            if chapter is None:
                selection += (self.start_batch.value(), self.batches.value(), self.batch_size.value())
        return selection

    def _take_pending_review(self):
        rows = self.pending_review
        if rows is not None:
            self.destroyed.disconnect(rows.close)
            self.pending_review = None
        return rows

    def _clear_source_results(self):
        if self.job_action != "doctor":
            # Discard this worker's view data even if the reader returns to its source before it exits.
            self.job_matches_source = False
        if (rows := self._take_pending_review()) is not None:
            rows.close()
        self.pending_sample = []
        self.job_events.clear()
        self.last_output = self.last_output_selection = None
        self.preview.set_pairs(None, [])
        self.review_summary.set_report(None, None)
        self.run_summary.clear()
        self.plan_timer.stop()
        self.plan_inputs = None
        self.plan_summary.setPlainText(PLAN_STALE if self.plan_text else PLAN_EMPTY)
        self.plan_text = ""
        self.results.setCurrentWidget(self.log)
        if self.process is not None and not self.job_matches_source:
            self.status.setText(PREVIOUS_BOOK_RUNNING)
        elif self.source.text().strip():
            self.status.setText("Выберите действие для текущей книги.")
        else:
            self.status.setText("Выберите книгу TXT, EPUB или FB2.")

    def _update_form(self):
        operation = self.operation.currentData()
        source = self.source.text().strip()
        if self.output_selection is not None and source != self.output_selection[0]:
            self._clear_source_results()
            previous_source = self.output_selection[0]
            if previous_source:
                self.glossary_paths[previous_source] = (self.glossary.text(), self.save_glossary.text())
            if previous_source or source in self.glossary_paths:
                glossary, export = self.glossary_paths.get(source, ("", ""))
                self.glossary.setText(glossary)
                self.save_glossary.setText(export)
            blocked = self.txt_map.blockSignals(True)
            self.txt_map.clear()
            self.txt_map.blockSignals(blocked)
            self.chapter_search.clear()
            self._set_chapters(())
            self.cache.clear()
        chapter = self.chapter.currentData() if operation == "sample" else None
        selection = (source, operation, chapter, self.chapter_revision if chapter is not None else None)
        result_selection = self._result_selection(selection)
        if (self.last_output_selection and self.last_output_selection[1] == "sample"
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
        valid = Path(source).suffix.lower() in {".txt", ".epub", ".fb2"}
        self.output.setPlaceholderText(str(default_output(Path(source), operation, chapter=chapter))
                                       if valid else "Рядом с исходником")
        is_txt = Path(source).suffix.lower() == ".txt"
        self.encoding.setEnabled(is_txt)
        self.txt_map.setEnabled(is_txt)
        self.txt_map_editor.setEnabled(is_txt and self.process is None)
        self.proofreading.setEnabled(operation == "translate")
        self.chapter_search.setEnabled(operation == "sample" and bool(self.chapter_entries))
        self.chapter_multiple.setEnabled(operation == "sample" and bool(self.chapter_entries))
        self.chapter_boundaries.setEnabled(valid and operation == "sample" and self.process is None)
        self._show_chapter_count()
        self.preview.term.setEnabled(self.process is None and bool(self.preview.terms(self.preview._current_pair())))
        self.chapter.setEnabled(operation == "sample" and self.chapter.count() > 1)
        self.load_chapters.setEnabled(valid and operation == "sample" and self.process is None)
        self.batches.setEnabled(operation == "sample" and chapter is None)
        self.start_batch.setEnabled(operation == "sample" and chapter is None)
        self.edit.setEnabled(operation != "glossary")
        self.review_edits.setEnabled(operation != "glossary" and self.edit.isChecked())
        self.repair_review.setEnabled(self.review_edits.isEnabled() and self.review_edits.isChecked())
        package = "каждый пакет" if self.repair_review.isEnabled() and self.repair_review.isChecked() else "пакет с изменениями"
        self.review_edits.setToolTip(f"Без кеша обычно нужен один запрос на {package}. При ошибке возможен повтор.")
        self.auto_glossary.setEnabled(operation != "glossary")
        self.save_glossary.setEnabled(operation != "glossary")
        self.run.setText(OPERATIONS[operation])
        self.run.setEnabled(valid and self.process is None)
        self.inspect.setEnabled(valid and self.process is None)
        self.check_login.setEnabled(self.process is None)
        result_available = self.last_output is not None and result_selection == self.last_output_selection
        self.open_result.setEnabled(result_available and self.process is None)
        self.open_result.setToolTip(str(self.last_output) if result_available else "")

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if self.process is None and any(Path(url.toLocalFile()).suffix.lower() in {".txt", ".epub", ".fb2"}
                                        for url in urls):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.process is not None:
            return
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() in {".txt", ".epub", ".fb2"}:
                self.source.setText(str(path))
                event.acceptProposedAction()
                break

    def _arguments(self, action, config, source, output, replacements):
        command = "inspect" if action == "boundaries" else action
        args = ["-m", "ai_translator.cli", command, "--json-events", f"--config={config}"]
        if txt_map := self._map_path():
            args.append(f"--txt-map={txt_map}")
        if self.cache.text().strip():
            args.append(f"--state={self.cache.text().strip()}")
        if self.glossary.text().strip():
            args.append(f"--glossary={self.glossary.text().strip()}")
        if source.suffix.lower() == ".txt" and self.encoding.text().strip():
            args.append(f"--encoding={self.encoding.text().strip()}")
        selection = self.operation.currentData() if command == "inspect" else action
        if action == "boundaries":
            args.append("--sample-boundaries")
        if command == "inspect":
            args += ["--for", selection]
        if selection != "glossary":
            if not self.auto_glossary.isChecked():
                args.append("--no-auto-glossary")
            if self.edit.isChecked():
                args.append("--edit")
                if self.review_edits.isChecked():
                    args.append("--repair-review" if self.repair_review.isChecked() else "--review-edits")
        if command != "inspect":
            args.append(f"--output={output}")
            if action == "translate" and self.proofreading.isChecked():
                args.append("--proofreading")
            if self.budget.value() >= 0:
                args += ["--max-calls", str(self.budget.value())]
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
                args += ["--batches", str(self.batches.value()), "--start-batch", str(self.start_batch.value())]
        if action == "sample":
            args.append("--sample-pairs")
            if self.edit.isChecked():
                args.append("--sample-versions")
        return args + ["--", str(source)]

    def start(self, action):
        if self.process is not None:
            return
        source_text = self.source.text().strip()
        source = Path(source_text)
        if action != "doctor" and not source.is_file():
            self.status.setText("Исходный файл не найден.")
            return
        sampling = action == "sample" or (action in ("inspect", "boundaries") and self.operation.currentData() == "sample")
        if sampling and self.chapter.currentData() is not None and not self._chapter_is_current(source):
            return
        if action not in ("doctor", "chapters"):
            try:
                profile = self._profile_text()
            except ValueError as exc:
                self.options.setCurrentIndex(1)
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
            self.status.setText(f"Не удалось открыть кеш. {exc}")
            return
        output = None
        replacements = []
        chapter = self.chapter.currentData() if action == "sample" else None
        if action in OPERATIONS:
            suggested = default_output(source, action, chapter=chapter)
            output = Path(self.output.text().strip()) if self.output.text().strip() else suggested
            if output.suffix.lower() != suggested.suffix:
                self.status.setText(f"Для этого действия укажите выходной файл {suggested.suffix.upper()}.")
                return
            destinations = [output]
            if action != "glossary" and self.save_glossary.text().strip():
                extra_glossary = Path(self.save_glossary.text().strip())
                if extra_glossary.suffix.lower() != ".json":
                    self.status.setText("Выходной глоссарий должен иметь расширение .json.")
                    self.options.setCurrentIndex(0)
                    self.save_glossary.setFocus()
                    return
                destinations.append(extra_glossary)
            reads = [source]
            if txt_map := self._map_path():
                reads.append(txt_map)
            if glossary := self.glossary.text().strip():
                reads.append(Path(glossary))
            try:
                validate_job_paths(reads, state, destinations, force=True)
                existing = [str(path) for path in destinations if path.exists() or path.is_symlink()]
            except (ValueError, OSError) as exc:
                self.status.setText(str(exc))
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
                self.status.setText(f"Не удалось подготовить настройки запуска. {exc}")
                return

        self._store_preferences()
        self.log.clear()
        if action == "inspect":
            self.budget_status.hide()
        if output is not None:
            self.job_snapshot = self._remember_last_run(action, source, output, profile)
            if self.job_snapshot is None:
                self.log.appendPlainText("Не удалось сохранить параметры последнего запуска.")
        if action in OPERATIONS:
            self.last_output = self.last_output_selection = None
        if action == "sample":
            self.preview.set_pairs(None, [])
        self.results.setCurrentIndex(0)
        self.status.setText({"doctor": "Проверка входа…", "chapters": "Чтение оглавления…"}.get(action, "Подготовка книги…"))
        self.progress.setRange(0, 0)
        self.pending_output = None
        self.pending_export = None
        self.pending_sample = []
        self.pending_glossary = {}
        self.review_read_error = ""
        self.job_action = action
        self.job_matches_source = True
        self.job_events = {}
        self.job_versions = action == "sample" and self.edit.isChecked()
        self.stdout = b""
        self.inspect_files = self._plan_file_versions() if action == "inspect" else None
        self.worker_success = ""
        self.worker_error = ""
        self.cancel_requested = False
        self.job_state = state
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
        process.start(sys.executable, args)

    def _read_stderr(self):
        content = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace").rstrip()
        if content:
            self.log.appendPlainText(content)

    def _read_events(self):
        chunks = (self.stdout + bytes(self.process.readAllStandardOutput())).split(b"\n")
        self.stdout = chunks.pop()
        for chunk in chunks:
            try:
                event = json.loads(chunk)
            except ValueError:
                self.log.appendPlainText(chunk.decode("utf-8", errors="replace"))
                continue
            kind, message = event["event"], event["message"]
            if not self.job_matches_source:
                if kind == "request_budget" and event.get("changed"):
                    self._clear_saved_limit(self.job_snapshot)
                if kind not in {"sample_glossary", "sample_pair", "proofreading_item", "chapters"}:
                    self.log.appendPlainText(message)
                continue
            if kind == "sample_glossary":
                self.pending_glossary = event["glossary"]
                continue
            if kind == "proofreading_item":
                if not self.review_read_error:
                    try:
                        if self.pending_review is None:
                            self.pending_review = ProofreadingRows()
                            self.destroyed.connect(self.pending_review.close)
                        self.pending_review.append(message)
                    except OSError as exc:
                        self.review_read_error = f"Не удалось загрузить адреса вычитки. {exc}"
                        self.log.appendPlainText(self.review_read_error)
                continue
            if kind in {"inspection", "sample_range", "plan", "cache_replay", "request_budget",
                        "requests", "usage", "output", "notice", "proofreading"}:
                self.job_events.setdefault(kind, event)
            if kind == "sample_pair":
                self.pending_sample.append(SamplePair(event["original"], event["translation"], event.get("draft"),
                                                      event.get("edited"), event.get("review_choice")))
                continue
            if kind == "chapters":
                entries = event["chapters"]
                self._set_chapters(entries, event["revision"])
                self._update_form()
                self.worker_success = (f"Глав с китайским текстом: {len(entries)}. Выберите главу для пробы."
                                       if entries else message)
                continue
            self.log.appendPlainText(message)
            if kind == "progress":
                self.status.setText(message)
                self.progress.setRange(0, event["total"])
                self.progress.setValue(event["current"] - 1)
            elif kind in ("error", "cancelled", "budget", "authentication"):
                self.worker_error = message
            elif kind == "authentication_ok":
                self.worker_success = message
            elif kind == "request_budget":
                self.job_events[kind] = event
                self._show_budget(event["attempts"], event["ceiling"])
                if event.get("changed"):
                    self.total_budget_mode.setCurrentIndex(0)
                    self._clear_saved_limit(self.job_snapshot)
                if event.get("phase") == "final":
                    self.budget_final_received = True
            elif kind == "output":
                if self.pending_output is None:
                    self.pending_output = Path(event["path"])
                else:
                    self.pending_export = Path(event["path"])

    def _plan_file_versions(self):
        source = Path(self.source.text().strip())
        files = [source]
        for control in (self.glossary, self.txt_map):
            if value := control.text().strip():
                files.append(Path(value))
        try:
            state = state_for_reading(Path(self.cache.text().strip()) if self.cache.text().strip()
                                      else default_state_path(source))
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
        events = self.job_events
        inspection = events["inspection"]
        selected = inspection["chapters"]
        action = inspection["operation"]
        title = OPERATIONS[action]
        if len(selected) > 10:
            title += f" · выбрано глав: {len(selected)}"
        elif selected:
            title += " · записи " + ", ".join(map(str, selected))
        elif action == "sample":
            title += f" · пакетов {inspection['selected_batches']} из {inspection['batches']}"
        else:
            title += f" · вся книга · блоков {inspection['units']}"
        plan = events["plan"]
        budget = events.get("request_budget", {})
        ceiling = budget.get("ceiling")
        attempts = budget.get("attempts", 0)
        mode = self.total_budget_mode.currentIndex()
        if mode == 1:
            pending = self.total_budget.value()
            effective = min(ceiling, pending) if ceiling is not None and self.limit_tighten_only else pending
        else:
            effective = None if mode == 2 else ceiling
        run_limit = self.budget.value()
        remaining = max(0, effective - attempts) if effective is not None else None
        ceiling_text = f"{attempts} / {ceiling}" if ceiling is not None else f"{attempts} учтено, потолок не задан"
        run_text = str(run_limit) if run_limit >= 0 else "без лимита"
        rows = [
            title, "",
            plan["message"], events["cache_replay"]["message"], "",
            f"В базе · {ceiling_text}.",
            f"Лимит новых запросов на запуск · {run_text}.",
        ]
        enabled = []
        if plan["auto_glossary"]:
            enabled.append("глоссарий")
        if action != "glossary":
            enabled.append("перевод")
        if plan["edit_enabled"]:
            enabled.append("редактура")
        if plan["conditional_review"] or plan["repair_review"]:
            enabled.append("сверка изменённых пакетов" if plan["conditional_review"] else "сверка всех пакетов")
        rows.insert(2, f"Этапы · {', '.join(enabled)}.")
        if mode:
            pending_text = "снять потолок" if effective is None else f"потолок {effective}"
            rows.append(f"Изменение при запуске · {pending_text}.")
        limits = [limit for limit in (remaining, run_limit) if limit is not None and limit >= 0]
        if limits:
            available = min(limits)
            rows.append(f"Доступно новых запросов · {available}.")
            if not available and not events["cache_replay"]["complete"]:
                rows.append("Кеш покрывает только часть запуска. Для продолжения нужны новые запросы.")
        if "sample_range" in events:
            rows.extend(("", events["sample_range"]["message"]))
        self.plan_text = "\n".join(rows)
        self.plan_inputs = self.inspect_files
        self.plan_summary.setPlainText(self.plan_text)
        self.plan_timer.start()
        self._check_plan_files()
        self.results.setCurrentWidget(self.plan_summary)

    def _finish_summary(self, success):
        events = self.job_events
        if self.job_action == "inspect" and success and "plan" in events:
            self._show_plan()
        elif self.job_action == "boundaries" and success:
            detail = events.get("sample_range", {}).get("message") or "В выбранной пробе нет китайского текста."
            self.run_summary.setPlainText(detail)
            self.status.setText("Границы пробы показаны во вкладке «Итог».")
            self.results.setCurrentWidget(self.run_summary)
        elif self.job_action in OPERATIONS:
            rows = [OPERATIONS[self.job_action]]
            if "notice" in events and success:
                self.status.setText("Китайский текст не найден.")
            rows.append(self.status.text())
            rows.extend(events[kind]["message"] for kind in ("requests", "usage") if kind in events)
            if "request_budget" in events:
                budget = events["request_budget"]
                ceiling = budget["ceiling"]
                label = f" / {ceiling}" if ceiling is not None else " · потолок не задан"
                rows.append(f"Запросов в базе · {budget['attempts']}{label}.")
            if self.pending_output is not None and success:
                rows.extend(("", f"Результат · {self.pending_output}"))
                if self.pending_export is not None:
                    rows.append(f"Глоссарий · {self.pending_export}")
            self.run_summary.setPlainText("\n".join(rows))
            if self.job_action == "translate" and success:
                self.review_summary.set_report(events.get("proofreading"), self._take_pending_review())
            if (rows := self._take_pending_review()) is not None:
                rows.close()
            if success and "proofreading" in events:
                if self.review_read_error:
                    self.review_summary.summary.setText(self.review_read_error)
                self.results.setCurrentWidget(self.review_summary)
            elif not success or self.job_action != "sample" or "notice" in events:
                self.results.setCurrentWidget(self.run_summary)
            self._check_plan_files()

    def _show_budget(self, attempts: int, ceiling: int | None) -> None:
        limit = f" / {ceiling}" if ceiling is not None else ""
        self.budget_status.setText(f"Запросов в базе · {attempts}{limit}")
        self.budget_status.show()

    def _refresh_budget(self, path: Path) -> int | None:
        self.budget_status.hide()
        try:
            path = state_for_reading(path)
            if not path.is_file():
                return None
            with open_state_readonly(path, timeout=0.2) as db:
                budget = read_request_budget(db)
        except (sqlite3.Error, OSError) as exc:
            self.log.appendPlainText(f"Не удалось прочитать общий лимит. {exc}")
            return None
        if budget is None:
            return None
        self._show_budget(*budget)
        return budget[1]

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

    def _remember_worker_group(self) -> None:
        self.worker_group = self.process.processId() or None
        if self.worker_group is not None and self.cancel_requested:
            self._signal_process_group(self.worker_group, signal.SIGINT)

    @staticmethod
    def _signal_process_group(group: int, sig: int) -> None:
        try:
            os.killpg(group, sig)
        except ProcessLookupError:
            pass

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.worker_error = self.process.errorString()
            self._finished(1, QProcess.ExitStatus.CrashExit)

    def _finished(self, code, exit_status):
        self._read_events()
        self._read_stderr()
        if self.worker_group is not None:
            # The worker has exited, but the rest of its session may still be running.
            self._signal_process_group(self.worker_group, signal.SIGKILL)
            self.worker_group = None
        self.process.deleteLater()
        self.process = None
        if self.job_matches_source and self.job_state is not None and (
            self.cancel_requested or exit_status == QProcess.ExitStatus.CrashExit or not self.budget_final_received
        ):
            ceiling = self._refresh_budget(self.job_state)
            if self.total_budget_mode.currentIndex() != 1 or (
                ceiling is not None and ceiling <= self.total_budget.value()
            ):
                self.total_budget_mode.setCurrentIndex(0)
                self._clear_saved_limit(self.job_snapshot)
            else:
                self._use_stricter_limit(True)
        self.job_state = None
        self.job_snapshot = None
        if self.job_config is not None:
            self.job_config.cleanup()
            self.job_config = None
        self.options.setEnabled(True)
        self.stop.setDisabled(True)
        self._update_form()
        self.progress.setRange(0, 1)
        success = code == 0 and exit_status == QProcess.ExitStatus.NormalExit
        self.progress.setValue(int(success and self.job_matches_source))
        if not self.job_matches_source:
            if self.status.text() == PREVIOUS_BOOK_RUNNING:
                self.status.setText("Выберите действие для текущей книги.")
        elif success:
            self.status.setText(self.worker_success or "Готово.")
            if self.pending_output:
                self.last_output = self.pending_output
                self.last_output_selection = self.job_selection
                self._update_form()
                if self.job_selection[1] == "sample" and self.job_selection == self._result_selection(self.output_selection):
                    self.preview.set_pairs(self.last_output, self.pending_sample, self.pending_glossary,
                                           versions_enabled=self.job_versions)
                    self.results.setCurrentWidget(self.preview)
        elif self.cancel_requested:
            self.status.setText("Остановлено. Повторный запуск использует готовые пакеты из кеша.")
        else:
            self.status.setText(self.worker_error or f"Переводчик завершился с кодом {code}. См. журнал.")
        if self.job_matches_source:
            self._finish_summary(success)
        if self.close_when_finished:
            self.close()

    def _open_result(self):
        if (self.open_result.isEnabled() and self.last_output
                and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_output)))):
            self.status.setText(f"Откройте файл вручную · {self.last_output}")

    def closeEvent(self, event):
        if self.process is not None:
            event.ignore()
            if QMessageBox.question(self, "Остановить работу и выйти?", "Готовые пакеты останутся в кеше.",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                                    ) == QMessageBox.StandardButton.Yes:
                self.close_when_finished = True
                self.cancel()
        else:
            self._store_preferences()
            self.review_summary.set_report(None, None)
            event.accept()


def main(argv: list[str] | None = None) -> int:
    configure_output()
    parser = argparse.ArgumentParser(
        prog="ai-translator-desktop", description="Десктопное приложение для литературного перевода книг.",
    )
    parser.add_argument("book", nargs="?", metavar="книга", help="Открыть книгу TXT, EPUB или FB2.")
    args = parser.parse_args(argv)
    if QApplication is None:
        print(QT_ERROR, file=sys.stderr)
        return 1
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Литературный перевод")
    window = Window()
    if args.book is not None:
        window.source.setText(args.book)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
