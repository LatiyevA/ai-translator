import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from .errors import toml_error
from .prices import Price
from .txt_reading import typed_text

STAGES = ("glossary", "translate", "edit", "review")
MAX_PARALLEL = 8
MAX_CONTEXT_CHARS = 6000
# A week: larger values overflow the timers of sockets and thread waits.
MAX_TIMEOUT = 7 * 24 * 3600
DEFAULT_MODELS = {
    "codex": ("gpt-6.2-sol",) * 4,
    "openai-api": ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.2-sol"),
    "claude-code": ("haiku", "sonnet", "sonnet", "sonnet"),
    "antigravity": ("gemini-3.8-flash",) * 4,
    "anthropic-api": ("claude-opus-5-5",) * 4,
}

# Ready wishes for «Стиль», in words that the model follows; docs/configuration.md lists them for the profile.
STYLES = {
    "Классическая проза": "Плавная литературная речь, как в изданных переводах китайской классики: полные предложения, без современных словечек.",
    "Уся и сянься": "Приподнятый тон старых легенд: сдержанный рассказ, учтивые обращения, без современных слов в речи героев.",
    "Веб-новелла": "Живой быстрый рассказ: короткие фразы, разговорные диалоги, никакого канцелярита.",
    "Игровой мир (ЛитРПГ)": "Живой быстрый рассказ. Сообщения системы в [квадратных скобках], слова игры как у русских игроков: уровень, навык, урон, перезарядка.",
    "Современный роман": "Естественная современная речь: рассказ нейтрален, у каждого героя свой голос.",
    "Для детей": "Простые ясные предложения и тёплый тон, без сложных слов и длинных оборотов.",
    "Обращения по-китайски": "Обращения оставляй русскими буквами: шисюн, шицзе, шифу, гэгэ.",
    "Обращения по-русски": "Обращения переводи: старший брат, старшая сестра, наставник, господин.",
}


@dataclass(frozen=True)
class Model:
    name: str
    reasoning: str = ""


@dataclass(frozen=True)
class Settings:
    provider: str
    models: dict[str, Model]
    batch_chars: int
    timeout: int
    fandom: str
    style: str
    # Chapters translated at once. Above 1, each chapter starts a fresh context chain.
    parallel: int = 1
    # Visible characters of neighbouring text sent as context. Changing them changes the cache keys.
    preceding_chars: int = 700
    following_chars: int = 400
    # The automatic glossary also says who a character is: the sex, age and manner of speech.
    character_notes: bool = False
    # Lines that a download site added to a TXT, such as its address, are left out of the book.
    skip_site_lines: bool = False
    # Dollars for a million tokens by model, where the profile knows better than the built-in list.
    prices: dict[str, Price] = field(default_factory=dict)


class ProfileSyntaxError(ValueError):
    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.detail = detail or message


class ModelSettingError(ValueError):
    def __init__(self, stage: str, field: str, message: str):
        super().__init__(f"[{stage}] {field} {message}")
        self.stage = stage
        self.field = field


def load_config(path: Path | None, provider: str | None, *, current: str | None = None) -> Settings:
    """``current`` is the provider in use: a profile without a provider line runs with it, not with the default."""
    try:
        content = typed_text(path) if path else ""
        if provider is None and current is not None and not _names_provider(content):
            provider = current
        return parse_config(content, provider)
    except UnicodeDecodeError:
        raise ValueError(f"Профиль {path} должен быть в кодировке UTF-8.") from None
    except ProfileSyntaxError as exc:
        raise ProfileSyntaxError(f"Не удалось прочитать профиль {path}: {exc.detail}.") from None
    except ValueError as exc:
        if path is None:
            raise
        # The same words on the command line would read as an error in the command's own options.
        text = str(exc)
        if len(text) > 1 and text[0].isupper() and text[1].islower():
            text = text[0].lower() + text[1:]
        exc.args = (f"Профиль {path}: {text.rstrip('.')}.",)
        raise


def _names_provider(content: str) -> bool:
    try:
        return "provider" in tomllib.loads(content.removeprefix("\ufeff"))
    except tomllib.TOMLDecodeError:
        return True  # parse_config reports the syntax error


def _stage_model(stage: str, table: dict, default_model: str) -> Model:
    name = table.get("model", default_model)
    default_effort = "medium" if stage in ("edit", "review") else "low"
    reasoning = table.get("reasoning", default_effort)
    if not isinstance(name, str) or not name.strip():
        raise ModelSettingError(stage, "model", "должен быть непустой строкой.")
    if not isinstance(reasoning, str):
        raise ModelSettingError(stage, "reasoning", "должен быть строкой.")
    name, reasoning = name.strip(), reasoning.strip()
    if name.startswith("-") or any(char.isspace() or not char.isprintable() for char in name):
        raise ModelSettingError(stage, "model", "должен быть идентификатором без пробелов и начального дефиса.")
    if reasoning and not re.fullmatch(r"[a-z][a-z0-9_-]*", reasoning):
        raise ModelSettingError(stage, "reasoning", "должен быть одним значением, например low, или пустой строкой.")
    return Model(name, reasoning)


def _by_stage(option: str, given: list[str]) -> dict[str, str]:
    """«high» is for every stage and «edit=high» for one, whichever comes first."""
    found: dict[str, str] = {}
    for word in sorted(",".join(given).split(",") if given else (), key=lambda part: "=" in part):
        stage, separator, value = word.rpartition("=")
        if separator and stage.strip() not in STAGES:
            raise ValueError(f"{option} {word}: этапы называются {', '.join(STAGES)}, например edit={value or 'high'}.")
        found |= {name: value.strip() for name in ([stage.strip()] if separator else STAGES)}
    return found


def overridden(settings: Settings, *, models: list[str], reasoning: list[str], style: str | None, fandom: str | None) -> Settings:
    """The settings with what the command line says in place of the profile."""
    names, levels = _by_stage("--model", models), _by_stage("--reasoning", [word.casefold() for word in reasoning])
    try:
        stages = {stage: _stage_model(stage, {"model": names.get(stage, model.name), "reasoning": levels.get(stage, model.reasoning)}, model.name)
                  for stage, model in settings.models.items()}
    except ModelSettingError as exc:
        raise ValueError(f"--{exc.field}: {str(exc).partition('] ')[2].partition(' ')[2]}") from None
    if style is not None:
        # A ready wish goes by its name, in any case of letters.
        style = {name.casefold(): wish for name, wish in STYLES.items()}.get(style.strip().casefold(), style)
    return replace(settings, models=stages, style=settings.style if style is None else style, fandom=settings.fandom if fandom is None else fandom)


def parse_prices(table: object) -> dict[str, Price]:
    """[prices."gpt-6.2-sol"] input = 2, cached_input = 0.1, output = 10: dollars for a million tokens."""
    if not isinstance(table, dict):
        raise ValueError('prices задаётся таблицами вида [prices."модель"].')
    prices = {}
    for model, row in table.items():
        if not isinstance(row, dict) or row.keys() - {"input", "cached_input", "output"} or not {"input", "output"} <= row.keys():
            raise ValueError(f'[prices."{model}"] принимает input, output и cached_input: доллары за миллион токенов.')
        for name, value in row.items():
            if type(value) not in (int, float) or not 0 <= value <= 10_000:
                raise ValueError(f'[prices."{model}"] {name} должен быть числом от 0 до 10000.')
        prices[model] = Price(float(row["input"]), float(row["cached_input"] if "cached_input" in row else row["input"]), float(row["output"]))
    return prices


def parse_config(content: str, provider: str | None = None) -> Settings:
    try:
        data = tomllib.loads(content.removeprefix("\ufeff"))
    except tomllib.TOMLDecodeError as exc:
        raise ProfileSyntaxError(f"Не удалось прочитать профиль: {toml_error(exc)}.", toml_error(exc)) from None
    known = {"provider", "batch_chars", "timeout", "fandom", "style", "parallel", "preceding_chars", "following_chars",
             "character_notes", "skip_site_lines", "prices"}
    if unknown := data.keys() - {*known, *STAGES}:
        raise ValueError(f"Неизвестные настройки: {', '.join(sorted(unknown))}")

    # A profile's models are names of its own provider: another provider from the command line uses its defaults.
    # The profile is still checked in full, so a typo in it is not hidden by the override.
    stored = data.get("provider", "codex")
    for name in (stored, provider or stored):
        if not isinstance(name, str) or name not in DEFAULT_MODELS:
            raise ValueError(f"Допустимые провайдеры: {', '.join(DEFAULT_MODELS)}.")
    foreign = provider is not None and "provider" in data and stored != provider
    provider = provider or stored
    # A profile without a provider line takes its models for whichever provider runs it.
    own = stored if "provider" in data else provider
    models = {}
    for stage, own_default, default_model in zip(STAGES, DEFAULT_MODELS[own], DEFAULT_MODELS[provider]):
        table = data.get(stage, {})
        if not isinstance(table, dict) or table.keys() - {"model", "reasoning"}:
            raise ValueError(f"[{stage}] принимает только model и reasoning.")
        models[stage] = _stage_model(stage, table, own_default)
        if foreign:
            models[stage] = _stage_model(stage, {}, default_model)

    batch_chars = data.get("batch_chars", 2400)
    timeout = data.get("timeout", 300)
    if type(batch_chars) is not int or not 400 <= batch_chars <= 12000:
        raise ValueError("batch_chars должен быть целым числом от 400 до 12000.")
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT:
        raise ValueError(f"timeout должен быть целым числом от 1 до {MAX_TIMEOUT} секунд.")
    parallel = data.get("parallel", 1)
    if type(parallel) is not int or not 1 <= parallel <= MAX_PARALLEL:
        raise ValueError(f"parallel должен быть целым числом от 1 до {MAX_PARALLEL}.")
    fandom, style = data.get("fandom", ""), data.get("style", "")
    if not isinstance(fandom, str) or not isinstance(style, str):
        raise ValueError("fandom и style должны быть строками.")
    context = {}
    for name, default in (("preceding_chars", 700), ("following_chars", 400)):
        value = data.get(name, default)
        if type(value) is not int or not 0 <= value <= MAX_CONTEXT_CHARS:
            raise ValueError(f"{name} должен быть целым числом от 0 до {MAX_CONTEXT_CHARS}.")
        context[name] = value
    switches = {name: data.get(name, False) for name in ("character_notes", "skip_site_lines")}
    for name, value in switches.items():
        if type(value) is not bool:
            raise ValueError(f"{name} должен быть true или false.")
    prices = parse_prices(data.get("prices", {}))
    return Settings(provider, models, batch_chars, timeout, fandom, style, parallel, **context,
                    character_notes=switches["character_notes"], skip_site_lines=switches["skip_site_lines"], prices=prices)
