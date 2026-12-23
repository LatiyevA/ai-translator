"""One list of names for the volumes of a series: every translated volume adds its names, the next one begins with them."""

import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path

from .pipeline import INVALID_TEXT, Glossary, GlossaryEntry, load_glossary, open_state_readonly, parse_glossary
from .publication import write_outputs
from .renaming import Renames
from .seal import seal, sealed


def _spellings(term: str, entry: str | GlossaryEntry) -> tuple[str, ...]:
    return (term,) if isinstance(entry, str) else (term, *entry.get("aliases", []))


def with_names(first: Glossary, second: Iterable[tuple[str, str | GlossaryEntry]]) -> Glossary:
    """The first names and those of the second that share no Chinese spelling with them."""
    result = dict(first)
    known = {spelling for term, entry in first.items() for spelling in _spellings(term, entry)}
    for term, entry in second:
        spellings = _spellings(term, entry)
        if known.isdisjoint(spellings):
            known.update(spellings)
            result[term] = entry
    return result


def load_series(path: Path) -> Glossary:
    """The names of the series; the first volume begins without the file."""
    return load_glossary(path) if path.exists() else {}


def _stored(db: sqlite3.Connection) -> Glossary | None:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'series_names'").fetchone():
        return None
    row = db.execute("SELECT body, mac FROM series_names WHERE id = 1").fetchone()
    return parse_glossary(row[0]) if row is not None and sealed("series", "", *row) else None


def begun_with(state: Path) -> Glossary | None:
    """The names of the series that the translation of the book began with.

    A book keeps them to its end: with the names that later volumes added, its finished batches would be asked again.
    """
    if not state.is_file():
        return None
    with open_state_readonly(state) as db:
        return _stored(db)


def begin(db: sqlite3.Connection, names: Glossary) -> None:
    """Remember the names that this book begins with, once."""
    if _stored(db) is not None:
        return
    body = json.dumps(names, ensure_ascii=False)
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS series_names (id INTEGER PRIMARY KEY CHECK (id = 1), body TEXT NOT NULL, mac TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO series_names VALUES (1, ?, ?)", (body, seal("series", "", body)))


def _renamed(entry: str | GlossaryEntry, renames: Renames) -> str | GlossaryEntry:
    if isinstance(entry, str):
        return renames.apply(entry, count=False)
    changed: GlossaryEntry = {**entry, "ru": renames.apply(entry["ru"], count=False),
                              "forms": [renames.apply(form, count=False) for form in entry["forms"]]}
    return changed


def _write(path: Path, names: Glossary) -> None:
    text = json.dumps(names, ensure_ascii=False, indent=2) + "\n"

    def write(target: Path) -> None:
        target.write_text(text, encoding="utf-8")
    write_outputs([(path, write)], True)


def add_names(path: Path, names: Glossary, renames: Renames) -> int:
    """Add the names of a finished volume, spelled as in its text; those that the file has stay as they are."""
    # Read again: another volume may have ended meanwhile.
    before = load_series(path)
    after = with_names(before, ((term, _renamed(entry, renames)) for term, entry in names.items() if not INVALID_TEXT.search(term)))
    if len(after) > len(before) or not path.exists():
        _write(path, after)
    return len(after) - len(before)


def rename_names(path: Path, renames: Renames) -> int:
    """Give the names of the series the spelling that the reader has chosen for a finished volume."""
    before = load_series(path)
    after: Glossary = {term: _renamed(entry, renames) for term, entry in before.items()}
    changed = sum(before[term] != after[term] for term in before)
    if changed:
        _write(path, after)
    return changed
