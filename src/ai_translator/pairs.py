"""The finished book as a table: every paragraph of the original beside its translation."""

import csv
from collections.abc import Callable, Iterator
from pathlib import Path

from .formats import Book, Unit

COLUMNS = ("Глава", "Оригинал", "Перевод")
MAX_CELL = 2 ** 31 - 1


TITLE_JOINT = " · "


def translated_title(title: str, titles: dict[str, str]) -> str:
    """The Chinese title of a chapter in the words of the book. A short chapter may carry the headings of two."""
    return titles.get(title) or TITLE_JOINT.join(titles.get(part) or part for part in title.split(TITLE_JOINT))


def book_pairs(book: Book, translation: Callable[[Unit], str | None]) -> Iterator[tuple[str, str, str]]:
    """The chapter, the original and the translation of every paragraph that has one, in the order of the book.

    The chapter is named by its translated heading. Tables of contents and headers of pages repeat the text and are left out.
    """
    starts = {(section, start): chapter.title for chapter in book.chapters for section, start, _ in chapter.spans[:1]}
    sections = [(index, section) for index, section in enumerate(book.sections)
                if not book.narrative_sections or index in book.narrative_sections]
    parts = {part for name in starts.values() for part in name.split(TITLE_JOINT)}
    titles: dict[str, str] = {}
    for _, section in sections:
        for unit in section:
            if (original := " ".join(unit.visible_text(unit.source).split())) in parts and (text := translation(unit)):
                titles.setdefault(original, " ".join(text.split()))
    title, opened = "", set()
    for index, section in sections:
        for place, unit in enumerate(section):
            original, text = unit.visible_text(unit.source).strip(), translation(unit)
            if (named := starts.get((index, place))) is not None:
                title = translated_title(named, titles)
            if book.narrative_sections and place == 0:
                # The name of an EPUB page: its own heading once more, or the name of the book on every page.
                if original in opened or len(section) > 1 and section[1].visible_text(section[1].source).strip() == original:
                    continue
                opened.add(original)
            if text and original:
                yield title, original, text.strip()


def _cell(text: str) -> str:
    """A spreadsheet runs a cell that starts like this as a formula, and the text comes from a book of unknown origin."""
    return "'" + text if text[:1] in ("=", "+", "@", "\t", "\r") or text[:1] == "-" and text[1:2].strip() else text


def write_pairs(path: Path, rows: Iterator[tuple[str, str, str]]) -> None:
    # Excel needs the mark at the start to read the Chinese and the Russian text.
    with path.open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(COLUMNS)
        writer.writerows(tuple(map(_cell, row)) for row in rows)


def read_pairs(path: Path) -> list[tuple[str, str, str]]:
    """The rows of a table that ``write_pairs`` made, with the texts as the book has them."""
    # A paragraph may be longer than the limit that the module sets for a cell.
    csv.field_size_limit(MAX_CELL)
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.reader(source)
        if tuple(next(rows, ())) != COLUMNS:
            raise ValueError("Это другая таблица.")
        return [(chapter, original, translation) for chapter, original, translation in (map(_text, row) for row in rows)]


def _text(cell: str) -> str:
    return cell[1:] if cell[:1] == "'" and _cell(cell[1:]) == cell else cell
