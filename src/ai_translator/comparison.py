"""Samples of one book side by side: the same paragraphs from other models or settings."""

import re
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from .checking import other_translation
from .markup import HAN
from .pairs import TABLES
from .paths import book_suffix
from .pipeline import paragraph_doubts
from .txt_reading import _read_limited, russian_text
from .webpage import PAGE_SUFFIXES

_LABEL = re.compile(r"\[[^\[\]\n]{1,80}\] ")
_MAX_BYTES = 32 * 1024 * 1024


def _name(path: Path) -> str:
    name = path.name[:-len(path.suffix)] if path.suffix else path.name
    return re.sub(r"[\[\]\s]+", " ", re.sub(r"\.(?:sample|pairs)(?:\.ru)?$", "", name)).strip()[:80] or "другая проба"


def _is_book(path: Path) -> bool:
    """A sample has the original above every paragraph, and a finished translation in TXT has none."""
    if path.suffix.lower() != ".txt":
        return book_suffix(path) in (".epub", ".fb2", ".fb2.zip") or path.suffix.lower() in PAGE_SUFFIXES
    data = _read_limited(path, _MAX_BYTES)
    try:
        return HAN.search(data.decode("utf-8-sig")) is None
    except UnicodeDecodeError:
        return russian_text(data) is not None


class Earlier:
    """The translations of an earlier sample, of a table that --save-pairs made, or of another translation of the whole book."""

    def __init__(self, path: Path, originals: Callable[[], Sequence[str]] = tuple):
        self.name = _name(path)
        self.found = 0
        self._table: dict[str, str] = {}
        self._blocks: dict[str, list[str]] = {}
        if path.suffix.lower() in TABLES or _is_book(path):
            for _, original, translation in other_translation(path, originals()):
                self._table.setdefault(original.strip(), translation.strip())
        elif path.suffix.lower() == ".txt":
            try:
                text = _read_limited(path, _MAX_BYTES).decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValueError(f"Проба {path.name} должна быть в кодировке UTF-8.") from None
            for block in re.split(r"\n{2,}", re.sub(r"\r*\n|\r", "\n", text).strip()):
                self._blocks.setdefault(block.partition("\n")[0].strip(), []).append(block)
        else:
            raise ValueError(f"--beside ждёт пробу TXT, таблицу {', '.join(TABLES)} или другой перевод книги, а не {path.name}.")

    def of(self, original: str) -> list[str]:
        """The lines of this paragraph, each with the name of its sample."""
        text = self._table.get(original.strip(), "")
        for block in self._blocks.get(original.strip().partition("\n")[0].strip(), ()):
            if block.startswith(original.strip() + "\n"):
                text = block[len(original.strip()) + 1:].strip()
                break
        if not text:
            return []
        self.found += 1
        # A sample that was itself put beside others already names its lines.
        return [text] if _LABEL.match(text) else [f"[{self.name}] {text}"]


def tally(pairs: Sequence[tuple[str, str]], name: str, others: Sequence[list[str]]) -> list[tuple[str, int, int]]:
    """How many paragraphs of every sample deserve a look, and how many it has: the checks of the proofreading, without requests."""
    counts: dict[str, list[int]] = {}

    def count(sample: str, original: str, translation: str) -> None:
        found = counts.setdefault(sample, [0, 0])
        found[0] += bool(paragraph_doubts(original, translation))
        found[1] += 1
    for (original, translation), lines in zip(pairs, others):
        count(name, original, translation)
        for named in "\n".join(lines).split("\n["):
            label, _, text = named.removeprefix("[").partition("] ")
            if text:
                count(label, original, text)
    return [(sample, doubtful, all_of_them) for sample, (doubtful, all_of_them) in counts.items()]


def side_by_side(pairs: Iterable[tuple[str, str]], name: str, others: Sequence[list[str]]) -> str:
    return "\n\n".join("\n".join([original, f"[{name}] {translation}", *lines]) for (original, translation), lines in zip(pairs, others))
