"""Samples of one book side by side: the same paragraphs from other models or settings."""

import re
from collections.abc import Iterable, Sequence
from pathlib import Path

from .pairs import TABLES, read_pairs
from .txt_reading import _read_limited

_LABEL = re.compile(r"\[[^\[\]\n]{1,80}\] ")
_MAX_BYTES = 32 * 1024 * 1024


def _name(path: Path) -> str:
    name = path.name[:-len(path.suffix)] if path.suffix else path.name
    return re.sub(r"[\[\]\s]+", " ", re.sub(r"\.(?:sample|pairs)(?:\.ru)?$", "", name)).strip()[:80] or "другая проба"


class Earlier:
    """The translations of an earlier sample, or of a table that --save-pairs made."""

    def __init__(self, path: Path):
        self.name = _name(path)
        self.found = 0
        self._table: dict[str, str] = {}
        self._blocks: dict[str, list[str]] = {}
        if path.suffix.lower() in TABLES:
            for _, original, translation in read_pairs(path):
                self._table.setdefault(original.strip(), translation.strip())
        elif path.suffix.lower() == ".txt":
            try:
                text = _read_limited(path, _MAX_BYTES).decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValueError(f"Проба {path.name} должна быть в кодировке UTF-8.") from None
            for block in re.split(r"\n{2,}", re.sub(r"\r*\n|\r", "\n", text).strip()):
                self._blocks.setdefault(block.partition("\n")[0].strip(), []).append(block)
        else:
            raise ValueError(f"--beside ждёт пробу TXT или таблицу {', '.join(TABLES)}, а не {path.name}.")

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


def side_by_side(pairs: Iterable[tuple[str, str]], name: str, others: Sequence[list[str]]) -> str:
    return "\n\n".join("\n".join([original, f"[{name}] {translation}", *lines]) for (original, translation), lines in zip(pairs, others))
