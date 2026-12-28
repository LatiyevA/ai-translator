"""A translation that somebody has made already, of the whole book or of its beginning, taken as it is: the model is asked only for the rest."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

from .added_lines import added_lines, left_out
from .checking import _CYRILLIC, Paragraph, _in_one_order, _numbered, _size, _steps, read_original, read_translation, with_genders
from .formats import ANCHOR, Unit
from .markup import HAN
from .learning import learned_glossary
from .pairs import TABLES, read_pairs
from .pipeline import INVALID_TEXT, Glossary, Piece, _with_marks

_SENTENCE = re.compile(r"(?<=[.!?…])[»”\"]?\s+(?=\W*[А-ЯЁ])")
# A translation has so many Russian letters for a Chinese character. Another book, paired by force, has far less or far more.
_LETTERS = 1.2, 9.0
# The translator's own lines and the text of a site have no original, but most of a translation has.
_PAIRED = 0.6


class Ready(NamedTuple):
    # The place of the paragraph in the book → its translation with the marks of the markup.
    texts: dict[int, str]
    names: Glossary


def _key(text: str) -> str:
    return "".join(text.split())


def _halves(text: str, share: float) -> tuple[str, str] | None:
    """The translation of two paragraphs that stands in one, parted at the end of a sentence."""
    ends = [match.end() for match in _SENTENCE.finditer(text)]
    if not ends:
        return None
    end = min(ends, key=lambda place: abs(place - share * len(text)))
    return text[:end].strip(), text[end:].strip()


def _parts(sources: Sequence[str], text: str) -> list[tuple[str, str]] | None:
    """The translation of several paragraphs parted between them."""
    found = []
    for place, one in enumerate(sources[:-1]):
        if (halves := _halves(text, _size(one) / sum(map(_size, sources[place:])))) is None:
            return None
        found.append((one, halves[0]))
        text = halves[1]
    return [*found, (sources[-1], text)]


def _of_book(path: Path, source: Sequence[Paragraph]) -> Iterator[tuple[str, str]]:
    translation = [item for item in read_translation(path) if _CYRILLIC.search(item.text) or not HAN.search(item.text)]
    strange = added_lines([item.text for item in source], [item.text for item in translation], sum(item.begins for item in source))
    asides = left_out([item.text for item in source], [item.begins for item in source], [item.text for place, item in enumerate(translation) if place not in strange])
    source = [item for place, item in enumerate(source) if place not in asides]
    translation = [item for place, item in enumerate(translation) if place not in strange]
    if not any(_CYRILLIC.search(item.text) for item in translation):
        raise ValueError(f"В книге {path.name} нет русского текста.")
    source, translation, _ = _in_one_order(list(source), translation)
    paired = characters = 0
    found: list[tuple[str, str]] = []
    whole_ones: list[tuple[str, str, str]] = []
    for first, take, second, give in _steps(source, translation):
        if not take or not give:
            continue
        text = " ".join(item.text for item in translation[second:second + give])
        paired += len(_CYRILLIC.findall(text))
        characters += sum(_size(item.text) for item in source[first:first + take])
        if take == 1:
            found.append((source[first].text, text))
        elif (parts := _parts([item.text for item in source[first:first + take]], text)) is not None:
            found += parts
        elif take == 2:
            whole_ones.append((source[first].text, source[first + 1].text, text))
    whole = sum(len(_CYRILLIC.findall(item.text)) for item in translation)
    if not characters or paired < whole * _PAIRED or not _LETTERS[0] <= paired / characters <= _LETTERS[1]:
        raise ValueError(f"{path.name} не похож на перевод этой книги: большинству его абзацев не нашлось пары.")
    ratio = paired / characters
    for one, other, text in whole_ones:
        # A single sentence for two paragraphs: more often one of them was left out than both were made one.
        letters = len(_CYRILLIC.findall(text)) / ratio
        nearest = min((one, other, one + other), key=lambda sources: abs(_size(sources) - letters))
        if nearest in (one, other):
            found.append((nearest, text))
    yield from found


def read_ready(path: Path, original: Path, units: Iterable[Unit], encoding: str | None, known: Glossary) -> Ready:
    """The translation of the paragraphs of the book from another book in Russian or a table of pairs, and the names in it that ``known`` lacks."""
    units = list(units)
    if path.suffix.lower() in TABLES:
        rows = [(source, translation) for _, source, translation in read_pairs(path)]
    else:
        source = read_original(original, encoding)
        rows = list(_of_book(path, source if any(HAN.search(item.text) for item in source) else
                             _numbered([" ".join(unit.visible_text(unit.source).split()) for unit in units])))
    rows = [(source, " ".join(translation.split())) for source, translation in rows if _CYRILLIC.search(translation) and not INVALID_TEXT.search(translation)]
    waiting: dict[str, list[str]] = defaultdict(list)
    for source_text, translation in rows:
        waiting[_key(source_text)].append(translation)
    for queue in waiting.values():
        queue.reverse()
    taken = {}
    for place, unit in enumerate(units):
        # The same heading stands in the table of contents and over its chapter: the last translation serves the rest of its places.
        if not (texts := waiting.get(_key(unit.visible_text(unit.source)))):
            continue
        text = texts.pop() if len(texts) > 1 else texts[0]
        if unit.markup_markers:
            piece = Piece(unit, unit.source, True, True, 0, 0, unit.link_labels, unit.positioned_labels)
            text = _with_marks(piece, {"translations": [{"id": 1, "text": text}]})["translations"][0]["text"]
        if ANCHOR.findall(text) == ANCHOR.findall(unit.source):
            taken[place] = text
    return Ready(taken, with_genders(learned_glossary(rows, known), (translation for _, translation in rows)))
